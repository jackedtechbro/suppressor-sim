#include "Solver.H"
#include "Kernels.H"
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
        double mass = 0, energy = 0, mz = 0, gas = 0, above = 0;
#ifdef AMREX_USE_OMP
#pragma omp parallel reduction(+:mass,energy,mz,gas,above)
#endif
        for (MFIter mfi(L.U); mfi.isValid(); ++mfi) {
            auto const& U = L.U[mfi].const_array();
            auto const& v = L.V1[mfi].const_array();
            auto const& m = L.mask[mfi].const_array();
            amrex::LoopOnCpu(mfi.validbox(), [&] (int i, int j, int k) {
                if (!m(i,j,k)) { return; }
                const Real w = v(i,j,k) * vol;
                mass += w * U(i,j,k,URHO);
                energy += w * U(i,j,k,UE);
                mz += w * U(i,j,k,UMZ);
                gas += w * U(i,j,k,UY);
                if (zlo + (k + 0.5) * dx[2] > m_plane_z) { above += w * U(i,j,k,URHO); }
            });
        }
        t.mass += mass; t.energy += energy; t.mz += mz; t.gas += gas; t.above += above;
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
        for (MFIter mfi(L.U); mfi.isValid(); ++mfi) {
            const Box b = mfi.validbox();
            if (k < b.smallEnd(2) || k > b.bigEnd(2)) { continue; }
            auto const& f = L.flux[2][mfi].const_array();
            auto const& m = L.mask[mfi].const_array();
            for (int j = b.smallEnd(1); j <= b.bigEnd(1); ++j) {
                for (int i = b.smallEnd(0); i <= b.bigEnd(0); ++i) {
                    if (m(i,j,k)) { flow += f(i,j,k,URHO) * dx[0] * dx[1]; }
                }
            }
        }
    }
    return flow;
}

void Solver::locate_probes ()
{
    for (auto& p : m_probes) {
        for (int lev = finest_level; lev >= 0 && p.lev < 0; --lev) {
            const IntVect iv = geom[lev].CellIndex(p.x.begin());
            auto const hits = boxArray(lev).intersections(Box(iv, iv));
            if (!hits.empty()) { p.lev = lev; p.box = hits[0].first; p.iv = iv; }
        }
        if (p.lev < 0) { amrex::Abort("probe " + p.name + " is outside the domain"); }
    }
}

void Solver::write_probes ()
{
    m_probe_file << m_time;
    for (auto const& p : m_probes) {
        auto const& L = m_lev[p.lev];
        if (L.V1[p.box](p.iv) <= 0) { m_probe_file << ",nan,nan"; continue; }
        Real u[NCONS], q[NPRIM];
        for (int m = 0; m < NCONS; ++m) { u[m] = L.U[p.box](p.iv, m); }
        cons_to_prim(u, q, m_eos, m_rho_min, m_p_min);
        m_probe_file << ',' << q[QP] << ',' << m_eos.temperature(q[QRHO], q[QP], q[QY]);
    }
    m_probe_file << '\n';
}

void Solver::write_diag (Real dt)
{
    const Totals t = totals();
    double pmax = 0, pmin = 1e30, rmin = 1e30, tmax = 0, smax = 0;
    for (int lev = 0; lev <= finest_level; ++lev) {
        auto const& L = m_lev[lev];
#ifdef AMREX_USE_OMP
#pragma omp parallel reduction(max:pmax,tmax,smax) reduction(min:pmin,rmin)
#endif
        for (MFIter mfi(L.U); mfi.isValid(); ++mfi) {
            auto const& U = L.U[mfi].const_array();
            auto const& v = L.V1[mfi].const_array();
            auto const& msk = L.mask[mfi].const_array();
            amrex::LoopOnCpu(mfi.validbox(), [&] (int i, int j, int k) {
                if (v(i,j,k) <= 0 || !msk(i,j,k)) { return; }
                Real u[NCONS], q[NPRIM];
                for (int m = 0; m < NCONS; ++m) { u[m] = U(i,j,k,m); }
                cons_to_prim(u, q, m_eos, m_rho_min, m_p_min);
                pmax = std::max(pmax, double(q[QP]));
                pmin = std::min(pmin, double(q[QP]));
                rmin = std::min(rmin, double(q[QRHO]));
                tmax = std::max(tmax, double(m_eos.temperature(q[QRHO], q[QP], q[QY])));
                smax = std::max(smax, std::hypot(q[QU], q[QV], q[QW]));
            });
        }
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
            std::vector<float> d(std::size_t(b.length(0)) * b.length(2) * 7);
            const std::size_t n = d.size() / 7;
            std::size_t c = 0;
            for (int k = h[3]; k <= h[4]; ++k) {
                for (int i = h[1]; i <= h[2]; ++i, ++c) {
                    const IntVect iv(i, j, k);
                    Real u[NCONS], q[NPRIM];
                    for (int m = 0; m < NCONS; ++m) { u[m] = L.U[mfi](iv, m); }
                    cons_to_prim(u, q, m_eos, m_rho_min, m_p_min);
                    const Real vals[7] = {L.V1[mfi](iv), q[QP], m_eos.temperature(q[QRHO], q[QP], q[QY]), q[QRHO], q[QU], q[QW], q[QY]};
                    for (int m = 0; m < 7; ++m) { d[m * n + c] = float(vals[m]); }
                }
            }
            f.write(reinterpret_cast<char const*>(d.data()), std::streamsize(d.size() * 4));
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
    std::vector<float> d(4 * n, std::nanf(""));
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
            amrex::LoopOnCpu(b, [&] (int i, int j, int k) {
                const IntVect iv = amrex::coarsen(IntVect(i, j, k), r);
                const std::size_t c = std::size_t(i - lo.x) + std::size_t(len.x) * (std::size_t(j - lo.y) + std::size_t(len.y) * std::size_t(k - lo.z));
                if (v(iv) <= 0) { for (int m = 0; m < 4; ++m) { d[m * n + c] = std::nanf(""); } return; }
                Real u[NCONS], q[NPRIM];
                for (int m = 0; m < NCONS; ++m) { u[m] = U(iv, m); }
                cons_to_prim(u, q, m_eos, m_rho_min, m_p_min);
                d[c] = float(q[QU]); d[n + c] = float(q[QV]); d[2 * n + c] = float(q[QW]); d[3 * n + c] = float(q[QP]);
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
