#include "Solver.H"
#include "Kernels.H"
#include <AMReX_Print.H>
#include <cmath>
#include <cstring>

using namespace amrex;

namespace {
// IEEE half precision, rounded to nearest: relative errors stay under 0.05 % and files are half the size.
std::uint16_t to_half (float f)
{
    std::uint32_t x;
    std::memcpy(&x, &f, 4);
    const std::uint32_t sign = (x >> 16) & 0x8000;
    const int e = int((x >> 23) & 255) - 112;
    const std::uint32_t m = x & 0x7fffff;
    if (e <= 0) {
        if (e < -10) { return std::uint16_t(sign); }
        return std::uint16_t(sign | (((m | 0x800000) + (1u << (13 - e))) >> (14 - e)));
    }
    const std::uint32_t h = (std::uint32_t(e) << 10) + ((m + 0x1000) >> 13);
    return std::uint16_t(sign | (h < 0x7bff ? h : 0x7bff));
}
}

// The file starts with "SSIMSRF1", the point count (int32), and x, y, z, nx, ny, nz, area per point (float32, SI).
// Every frame is the time (float64), then gauge pressure in tens of Pa and u, v, w in m/s per point (float16).
// Points with no gas are NaN.
void Solver::build_surface ()
{
    if (m_surf_r <= 0) { return; }
    const double h = m_surf_h, r = m_surf_r;
    const int nz = std::max(1, int(std::lround((m_surf_z1 - m_surf_z0) / h)));
    auto ring = [&] (double radius, double z, double normal_z, double area, double gap) {
        const int n = 4 * std::max(1, int(std::lround(2 * M_PI * radius / gap / 4)));
        for (int a = 0; a < n; ++a) {
            const double c = std::cos(2 * M_PI * (a + 0.5) / n), s = std::sin(2 * M_PI * (a + 0.5) / n);
            m_surf.push_back({radius * c, radius * s, z, normal_z == 0 ? c : 0, normal_z == 0 ? s : 0, normal_z, area / n});
        }
    };
    const double dz = (m_surf_z1 - m_surf_z0) / nz;
    for (int k = 0; k < nz; ++k) { ring(r, m_surf_z0 + (k + 0.5) * dz, 0, 2 * M_PI * r * dz, h); }
    // The caps are finer near the axis, where the bullet crosses them.
    const double core = std::min(0.016, r / 2);
    for (int part = 0; part < 2; ++part) {
        const double from = part ? core : 0, to = part ? r : core, gap = part ? h : std::min(h, 0.002);
        const int nr = std::max(1, int(std::lround((to - from) / gap)));
        const double dr = (to - from) / nr;
        for (int k = 0; k < nr; ++k) {
            const double middle = from + (k + 0.5) * dr, area = 2 * M_PI * middle * dr;
            ring(middle, m_surf_z0, -1, area, gap);
            ring(middle, m_surf_z1, 1, area, gap);
        }
    }
    locate_surface();
    if (!m_restart) {
        m_surface_file.open(m_out + "/surface.bin", std::ios::binary);
        const std::int32_t n = std::int32_t(m_surf.size());
        m_surface_file.write("SSIMSRF1", 8);
        m_surface_file.write(reinterpret_cast<char const*>(&n), 4);
        for (auto const& p : m_surf) {
            for (double v : p) { const float f = float(v); m_surface_file.write(reinterpret_cast<char const*>(&f), 4); }
        }
    }
    amrex::Print() << "recording surface: " << m_surf.size() << " points every " << m_surf_dt * 1e6 << " us, "
                   << 8e-6 * double(m_surf.size()) * m_stop / m_surf_dt << " MB for the whole run\n";
}

void Solver::locate_surface ()
{
    if (m_surf.empty()) { return; }
    std::vector<SurfacePoint> cells(m_surf.size());
    std::vector<int> found(m_surf.size(), 0);
    for (int lev = finest_level; lev >= 0; --lev) {
        for (std::size_t n = 0; n < m_surf.size(); ++n) {
            if (found[n]) { continue; }
            IntVect iv;
            RealVect x;
            for (int d = 0; d < 3; ++d) {
                x[d] = (m_surf[n][d] - geom[lev].ProbLo(d)) / geom[lev].CellSize(d);
                iv[d] = int(std::floor(x[d]));
            }
            auto const hits = boxArray(lev).intersections(Box(iv, iv));
            if (hits.empty()) { continue; }
            auto& c = cells[n];
            c.U = m_lev[lev].U[hits[0].first].const_array();
            c.V = m_lev[lev].V1[hits[0].first].const_array();
            for (int d = 0; d < 3; ++d) {
                c.iv[d] = int(std::floor(x[d] - 0.5));
                c.w[d] = x[d] - 0.5 - c.iv[d];
            }
            found[n] = 1;
        }
    }
    for (int f : found) { if (!f) { amrex::Abort("the recording surface leaves the domain"); } }
    m_surf_cells = to_device(cells);
}

void Solver::write_surface ()
{
    const int n = int(m_surf.size());
    Gpu::DeviceVector<Real> found(4 * n);
    auto const* cell = m_surf_cells.data();
    auto* out = found.data();
    const Eos eos = m_eos;
    const Real rmin = m_rho_min, pmin = m_p_min, p0 = m_p0;
    ParallelFor(n, [=] AMREX_GPU_DEVICE (int c) {
        auto const& s = cell[c];
        Real sum[4] = {}, total = 0;
        for (int b = 0; b < 8; ++b) {
            const int o[3] = {b & 1, (b >> 1) & 1, b >> 2};
            const IntVect iv(s.iv[0] + o[0], s.iv[1] + o[1], s.iv[2] + o[2]);
            if (s.V(iv) <= 0) { continue; }
            Real w = 1, u[NCONS], q[NPRIM];
            for (int d = 0; d < 3; ++d) { w *= o[d] ? s.w[d] : 1 - s.w[d]; }
            for (int m = 0; m < NCONS; ++m) { u[m] = s.U(iv,m); }
            cons_to_prim(u, q, eos, rmin, pmin);
            sum[0] += w * (q[QP] - p0);
            for (int d = 0; d < 3; ++d) { sum[1+d] += w * q[QU+d]; }
            total += w;
        }
        for (int m = 0; m < 4; ++m) { out[4*c+m] = total > 0 ? sum[m] / total : Real(1e30); }
    });
    std::vector<Real> host(4 * std::size_t(n));
    Gpu::copy(Gpu::deviceToHost, found.begin(), found.end(), host.begin());
    std::vector<std::uint16_t> packed(host.size());
    for (std::size_t m = 0; m < host.size(); ++m) { packed[m] = host[m] > 1e29 ? 0x7e00 : to_half(float(m % 4 ? host[m] : 0.1 * host[m])); }
    const double t = m_time;
    m_surface_file.write(reinterpret_cast<char const*>(&t), 8);
    m_surface_file.write(reinterpret_cast<char const*>(packed.data()), std::streamsize(2 * packed.size()));
    while (m_next_surf <= m_time * (1 + 1e-12)) { m_next_surf += m_surf_dt; }
}
