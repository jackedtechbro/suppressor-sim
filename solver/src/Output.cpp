#include "Solver.H"
#include "Kernels.H"
#include <AMReX_ParReduce.H>
#include <AMReX_Print.H>
#include <cmath>
#include <iomanip>
#include <sstream>

using namespace amrex;

Solver::Totals Solver::totals () const
{
    Totals t;
    for (int lev = 0; lev <= finest_level; ++lev) {
        auto const& L = m_lev[lev];
        auto const dx = geom[lev].CellSizeArray();
        const Real zlo = geom[lev].ProbLo(2), vol = dx[0] * dx[1] * dx[2];
        const Real plane = m_plane_z;
        auto const& U = L.U.const_arrays();
        auto const& v = L.V1.const_arrays();
        auto const& msk = L.mask.const_arrays();
        const auto sum = ParReduce(TypeList<ReduceOpSum, ReduceOpSum, ReduceOpSum, ReduceOpSum, ReduceOpSum>{},
                                   TypeList<Real, Real, Real, Real, Real>{}, L.U, IntVect(0),
            [=] AMREX_GPU_DEVICE (int b, int i, int j, int k) -> GpuTuple<Real, Real, Real, Real, Real> {
                if (!msk[b](i,j,k)) { return {0, 0, 0, 0, 0}; }
                const Real w = v[b](i,j,k) * vol, mass = w * U[b](i,j,k,URHO);
                return {mass, w * U[b](i,j,k,UE), w * U[b](i,j,k,UMZ), w * U[b](i,j,k,UY),
                        zlo + (k + 0.5) * dx[2] > plane ? mass : Real(0)};
            });
        t.mass += amrex::get<0>(sum); t.energy += amrex::get<1>(sum); t.mz += amrex::get<2>(sum);
        t.gas += amrex::get<3>(sum); t.above += amrex::get<4>(sum);
    }
    return t;
}

// Mass flow in kg/s through the plane, over the last step. The plane should lie on a cell face of every level it crosses.
double Solver::plane_flow () const
{
    double flow = 0;
    for (int lev = 0; lev <= finest_level; ++lev) {
        auto const& L = m_lev[lev];
        auto const dx = geom[lev].CellSizeArray();
        const int k = int(std::lround((m_plane_z - geom[lev].ProbLo(2)) / dx[2]));
        const Real area = dx[0] * dx[1];
        ReduceOps<ReduceOpSum> ops;
        ReduceData<Real> sum(ops);
        for (MFIter mfi(L.U); mfi.isValid(); ++mfi) {
            Box b = mfi.validbox();
            if (k < b.smallEnd(2) || k > b.bigEnd(2)) { continue; }
            b.setRange(2, k);
            auto const& f = L.flux[2][mfi].const_array();
            auto const& m = L.mask[mfi].const_array();
            ops.eval(b, sum, [=] AMREX_GPU_DEVICE (int i, int j, int kk) -> GpuTuple<Real> {
                return {m(i,j,kk) ? f(i,j,kk,URHO) * area : Real(0)};
            });
        }
        flow += amrex::get<0>(sum.value(ops));
    }
    return flow;
}

void Solver::locate_probes ()
{
    for (auto& p : m_probes) {
        p.lev = -1;
        for (int lev = finest_level; lev >= 0 && p.lev < 0; --lev) {
            const IntVect iv = geom[lev].CellIndex(p.x.begin());
            auto const hits = boxArray(lev).intersections(Box(iv, iv));
            if (!hits.empty()) { p.lev = lev; p.box = hits[0].first; p.iv = iv; }
        }
        if (p.lev < 0) { amrex::Abort("probe " + p.name + " is outside the domain"); }
    }
    std::vector<ProbeCell> cells;
    for (auto const& p : m_probes) {
        cells.push_back({m_lev[p.lev].U[p.box].const_array(), m_lev[p.lev].V1[p.box].const_array(), p.iv});
    }
    m_probe_cells = to_device(cells);
}

void Solver::write_probes ()
{
    const int n = int(m_probes.size());
    Gpu::DeviceVector<Real> found(2 * n);
    std::vector<Real> pT(2 * n);
    if (n > 0) {
        auto const* cell = m_probe_cells.data();
        auto* out = found.data();
        const Eos eos = m_eos;
        const Real rmin = m_rho_min, pmin = m_p_min;
        ParallelFor(n, [=] AMREX_GPU_DEVICE (int c) {
            auto const& p = cell[c];
            out[2*c] = -1;
            if (p.V(p.iv) <= 0) { return; }
            Real u[NCONS], q[NPRIM];
            for (int m = 0; m < NCONS; ++m) { u[m] = p.U(p.iv, m); }
            cons_to_prim(u, q, eos, rmin, pmin);
            out[2*c] = q[QP];
            out[2*c+1] = eos.temperature(q[QRHO], q[QP], q[QY]);
        });
        Gpu::copy(Gpu::deviceToHost, found.begin(), found.end(), pT.begin());
    }
    m_probe_file << m_time;
    for (int c = 0; c < n; ++c) {
        if (pT[2*c] < 0) { m_probe_file << ",nan,nan"; }
        else { m_probe_file << ',' << pT[2*c] << ',' << pT[2*c+1]; }
    }
    m_probe_file << '\n';
}

void Solver::write_diag (Real dt)
{
    const Totals t = totals();
    Real pmax = 0, pmin = 1e30, rmin = 1e30, tmax = 0, smax = 0;
    const Eos eos = m_eos;
    const Real rho_min = m_rho_min, p_min = m_p_min;
    for (int lev = 0; lev <= finest_level; ++lev) {
        auto const& L = m_lev[lev];
        auto const& U = L.U.const_arrays();
        auto const& v = L.V1.const_arrays();
        auto const& msk = L.mask.const_arrays();
        const auto r = ParReduce(TypeList<ReduceOpMax, ReduceOpMin, ReduceOpMin, ReduceOpMax, ReduceOpMax>{},
                                 TypeList<Real, Real, Real, Real, Real>{}, L.U, IntVect(0),
            [=] AMREX_GPU_DEVICE (int b, int i, int j, int k) -> GpuTuple<Real, Real, Real, Real, Real> {
                if (v[b](i,j,k) <= 0 || !msk[b](i,j,k)) { return {0, 1e30, 1e30, 0, 0}; }
                Real u[NCONS], q[NPRIM];
                for (int m = 0; m < NCONS; ++m) { u[m] = U[b](i,j,k,m); }
                cons_to_prim(u, q, eos, rho_min, p_min);
                return {q[QP], q[QP], q[QRHO], eos.temperature(q[QRHO], q[QP], q[QY]),
                        std::sqrt(q[QU]*q[QU] + q[QV]*q[QV] + q[QW]*q[QW])};
            });
        pmax = std::max(pmax, amrex::get<0>(r));
        pmin = std::min(pmin, amrex::get<1>(r));
        rmin = std::min(rmin, amrex::get<2>(r));
        tmax = std::max(tmax, amrex::get<3>(r));
        smax = std::max(smax, amrex::get<4>(r));
    }
    m_diag_file << m_step << ',' << m_time << ',' << dt << ',' << t.mass << ',' << t.energy << ',' << t.mz << ','
                << t.gas << ',' << t.above << ',' << pmax << ',' << pmin << ',' << rmin << ',' << tmax << ',' << smax << ','
                << (m_bullet.active ? m_bullet.base(m_time) : 0.0) << ',' << m_fixes << ','
                << plane_flow() << std::endl;
    m_probe_file.flush();
}

// Mid-plane (y just above 0) of every level: int32 lev,ilo,ihi,klo,khi, then float32 V,p,T,rho,u,w,Y with i fastest.
void Solver::write_slice ()
{
    std::ostringstream name;
    name << m_out << "/slice_" << std::setw(5) << std::setfill('0') << m_nslice++ << ".bin";
    std::ofstream f(name.str(), std::ios::binary);
    const double head[2] = {m_time, m_bullet.active ? m_bullet.base(m_time) : 0.0};
    f.write(reinterpret_cast<char const*>(head), sizeof(head));
    const Eos eos = m_eos;
    const Real rmin = m_rho_min, pmin = m_p_min;
    for (int lev = 0; lev <= finest_level; ++lev) {
        auto const& L = m_lev[lev];
        const int j = geom[lev].CellIndex(RealVect(geom[lev].ProbLo(0), 1e-9, geom[lev].ProbLo(2)).begin())[1];
        const double g[3] = {geom[lev].ProbLo(0), geom[lev].ProbLo(2), geom[lev].CellSize(0)};
        for (MFIter mfi(L.U); mfi.isValid(); ++mfi) {
            const Box b = mfi.validbox();
            if (j < b.smallEnd(1) || j > b.bigEnd(1)) { continue; }
            const std::int32_t h[5] = {lev, b.smallEnd(0), b.bigEnd(0), b.smallEnd(2), b.bigEnd(2)};
            f.write(reinterpret_cast<char const*>(h), sizeof(h));
            f.write(reinterpret_cast<char const*>(g), sizeof(g));
            Box flat = b;
            flat.setRange(1, j);
            BaseFab<float> out(flat, 7, The_Pinned_Arena());
            auto const& d = out.array();
            auto const& U = L.U[mfi].const_array();
            auto const& v = L.V1[mfi].const_array();
            ParallelFor(flat, [=] AMREX_GPU_DEVICE (int i, int jj, int k) {
                Real u[NCONS], q[NPRIM];
                for (int m = 0; m < NCONS; ++m) { u[m] = U(i,jj,k,m); }
                cons_to_prim(u, q, eos, rmin, pmin);
                const Real vals[7] = {v(i,jj,k), q[QP], eos.temperature(q[QRHO], q[QP], q[QY]), q[QRHO], q[QU], q[QW], q[QY]};
                for (int m = 0; m < 7; ++m) { d(i,jj,k,m) = float(vals[m]); }
            });
            Gpu::streamSynchronize();
            f.write(reinterpret_cast<char const*>(out.dataPtr()), std::streamsize(out.size() * 4));
        }
    }
}

// 3D box: float64 time, bullet base; int32 nx,ny,nz; float32 x0,y0,z0,dx (first cell's corner); float32 scale[4];
// then int16 u,v,w,p with x fastest. Value = int16 * scale, and -32768 marks solid.
void Solver::write_field ()
{
    const int out = std::min(m_field_level, finest_level);
    auto const& g = geom[out];
    const Box region = Box(g.CellIndex(m_field_box.data()), g.CellIndex(m_field_box.data() + 3)) & g.Domain();
    const std::size_t n = std::size_t(region.numPts());
    const float solid = std::nanf("");
    BaseFab<float> gathered(region, 4, The_Pinned_Arena());
    float* d = gathered.dataPtr();
    std::fill_n(d, 4 * n, solid);
    auto const& a = gathered.array();
    const Eos eos = m_eos;
    const Real rmin = m_rho_min, pmin = m_p_min;
    const auto lo = amrex::lbound(region);
    const auto len = amrex::length(region);
    for (int lev = 0; lev <= out; ++lev) {
        auto const& L = m_lev[lev];
        const int r = 1 << (out - lev);
        for (MFIter mfi(L.U); mfi.isValid(); ++mfi) {
            const Box b = amrex::refine(mfi.validbox(), r) & region;
            if (b.isEmpty()) { continue; }
            auto const& U = L.U[mfi].const_array();
            auto const& v = L.V1[mfi].const_array();
            ParallelFor(b, [=] AMREX_GPU_DEVICE (int i, int j, int k) {
                const IntVect iv = amrex::coarsen(IntVect(i, j, k), r);
                if (v(iv) <= 0) { for (int m = 0; m < 4; ++m) { a(i,j,k,m) = solid; } return; }
                Real u[NCONS], q[NPRIM];
                for (int m = 0; m < NCONS; ++m) { u[m] = U(iv, m); }
                cons_to_prim(u, q, eos, rmin, pmin);
                a(i,j,k,0) = float(q[QU]); a(i,j,k,1) = float(q[QV]); a(i,j,k,2) = float(q[QW]); a(i,j,k,3) = float(q[QP]);
            });
        }
    }
    float scale[4];
    std::vector<std::int16_t> s(4 * n);
    for (std::size_t m = 0; m < 4; ++m) {
        float top = 1e-30f;
        for (std::size_t c = 0; c < n; ++c) { if (!std::isnan(d[m * n + c])) { top = std::max(top, std::abs(d[m * n + c])); } }
        scale[m] = top / 32767;
        for (std::size_t c = 0; c < n; ++c) {
            const float x = d[m * n + c];
            s[m * n + c] = std::isnan(x) ? std::int16_t(-32768) : std::int16_t(std::lround(x / scale[m]));
        }
    }
    std::ostringstream name;
    name << m_out << "/field_" << std::setw(5) << std::setfill('0') << m_nfield++ << ".bin";
    std::ofstream f(name.str(), std::ios::binary);
    const double head[2] = {m_time, m_bullet.active ? m_bullet.base(m_time) : 0.0};
    const std::int32_t dims[3] = {len.x, len.y, len.z};
    const float grid[4] = {float(g.ProbLo(0) + lo.x * g.CellSize(0)), float(g.ProbLo(1) + lo.y * g.CellSize(1)),
                           float(g.ProbLo(2) + lo.z * g.CellSize(2)), float(g.CellSize(0))};
    f.write(reinterpret_cast<char const*>(head), sizeof(head));
    f.write(reinterpret_cast<char const*>(dims), sizeof(dims));
    f.write(reinterpret_cast<char const*>(grid), sizeof(grid));
    f.write(reinterpret_cast<char const*>(scale), sizeof(scale));
    f.write(reinterpret_cast<char const*>(s.data()), std::streamsize(s.size() * 2));
}
