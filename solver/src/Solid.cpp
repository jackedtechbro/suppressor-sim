#include "Solid.H"
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <sstream>
#include <stdexcept>

void Solid::add_sphere (double x, double y, double z, double r) { m_spheres.push_back({x, y, z, r}); }
void Solid::add_tube (double rin, double rout, double z0, double z1) { m_tubes.push_back({rin, rout, z0, z1}); }

void Solid::add_stl (std::string const& path, double scale)
{
    std::ifstream f(path, std::ios::binary);
    if (!f) { throw std::runtime_error("cannot open " + path); }
    std::string data((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
    Mesh m;
    m.path = path;
    std::uint32_t n = 0;
    if (data.size() >= 84) { std::memcpy(&n, data.data() + 80, 4); }
    if (data.size() == 84 + std::size_t(n) * 50) {
        m.tris.resize(n);
        for (std::uint32_t t = 0; t < n; ++t) {
            std::memcpy(m.tris[t].data(), data.data() + 84 + std::size_t(t) * 50 + 12, 36);
        }
    } else {
        std::istringstream in(data);
        std::string w;
        std::vector<float> v;
        while (in >> w) {
            if (w == "vertex") { float a, b, c; in >> a >> b >> c; v.insert(v.end(), {a, b, c}); }
        }
        for (std::size_t i = 0; i + 9 <= v.size(); i += 9) {
            std::array<float, 9> t;
            std::copy_n(v.begin() + long(i), 9, t.begin());
            m.tris.push_back(t);
        }
    }
    if (m.tris.empty()) { throw std::runtime_error("no triangles in " + path); }

    m.x0 = m.y0 = 1e30; m.x1 = m.y1 = -1e30;
    for (auto& t : m.tris) {
        for (auto& c : t) {
            if (!std::isfinite(c)) { throw std::runtime_error(path + ": a vertex is not a finite number"); }
            c = float(c * scale);
        }
        for (int k = 0; k < 9; k += 3) {
            m.x0 = std::min(m.x0, double(t[k])); m.x1 = std::max(m.x1, double(t[k]));
            m.y0 = std::min(m.y0, double(t[k+1])); m.y1 = std::max(m.y1, double(t[k+1]));
        }
    }
    m.h = std::max(m.x1 - m.x0, m.y1 - m.y0) / 128 + 1e-12;
    m.nx = int((m.x1 - m.x0) / m.h) + 1;
    m.ny = int((m.y1 - m.y0) / m.h) + 1;
    std::vector<std::vector<int>> bins(std::size_t(m.nx) * m.ny);
    for (int t = 0; t < int(m.tris.size()); ++t) {
        auto const& a = m.tris[t];
        const int i0 = int((std::min({a[0], a[3], a[6]}) - m.x0) / m.h);
        const int i1 = int((std::max({a[0], a[3], a[6]}) - m.x0) / m.h);
        const int j0 = int((std::min({a[1], a[4], a[7]}) - m.y0) / m.h);
        const int j1 = int((std::max({a[1], a[4], a[7]}) - m.y0) / m.h);
        for (int j = std::max(j0, 0); j <= std::min(j1, m.ny - 1); ++j) {
            for (int i = std::max(i0, 0); i <= std::min(i1, m.nx - 1); ++i) { bins[std::size_t(j) * m.nx + i].push_back(t); }
        }
    }
    m.start.push_back(0);
    for (auto const& b : bins) {
        m.items.insert(m.items.end(), b.begin(), b.end());
        m.start.push_back(int(m.items.size()));
    }
    m_meshes.push_back(std::move(m));
}

void Solid::column (double x, double y, Intervals& out) const
{
    out.clear();
    for (auto const& s : m_spheres) {
        const double d2 = s[3]*s[3] - (x-s[0])*(x-s[0]) - (y-s[1])*(y-s[1]);
        if (d2 > 0) { out.emplace_back(s[2] - std::sqrt(d2), s[2] + std::sqrt(d2)); }
    }
    const double r = std::hypot(x, y);
    for (auto const& t : m_tubes) {
        if (r >= t[0] && r < t[1]) { out.emplace_back(t[2], t[3]); }
    }
    for (auto const& m : m_meshes) {
        if (x < m.x0 || x > m.x1 || y < m.y0 || y > m.y1) { continue; }
        m.count->asked.fetch_add(1, std::memory_order_relaxed);
        const std::size_t before = out.size();
        bool ok = false;
        // Round coordinates often hit vertices and edges, so lines are nudged, and nudged again if the count is off.
        for (int n = 1; n <= 4 && !ok; ++n) {
            out.resize(before);
            ok = cross(m, x + n * n * 1.37e-9, y + n * n * 2.71e-9, out);
        }
        if (!ok) { m.count->bad.fetch_add(1, std::memory_order_relaxed); }
    }
}

bool Solid::cross (Mesh const& m, double px, double py, Intervals& out)
{
    const int i = std::clamp(int((px - m.x0) / m.h), 0, m.nx - 1), j = std::clamp(int((py - m.y0) / m.h), 0, m.ny - 1);
    const int bin = j * m.nx + i;
    thread_local std::vector<std::pair<double, int>> hits;
    hits.clear();
    for (int q = m.start[bin]; q < m.start[bin + 1]; ++q) {
        auto const& t = m.tris[m.items[q]];
        const double ax = t[0] - px, ay = t[1] - py, bx = t[3] - px, by = t[4] - py, cx = t[6] - px, cy = t[7] - py;
        const double wa = bx * cy - by * cx, wb = cx * ay - cy * ax, wc = ax * by - ay * bx;
        const double area = wa + wb + wc;
        if (area == 0) { continue; }
        if ((area > 0 && wa >= 0 && wb >= 0 && wc >= 0) || (area < 0 && wa <= 0 && wb <= 0 && wc <= 0)) {
            // An upward-facing triangle is where a rising line leaves the solid.
            hits.emplace_back((wa * t[2] + wb * t[5] + wc * t[8]) / area, area > 0 ? -1 : 1);
        }
    }
    std::sort(hits.begin(), hits.end());
    int depth = 0, lowest = 0;
    double z0 = 0;
    for (auto const& h : hits) {
        const int next = depth + h.second;
        if (depth <= 0 && next > 0) { z0 = h.first; }
        if (depth > 0 && next <= 0) { out.emplace_back(z0, h.first); }
        depth = next;
        lowest = std::min(lowest, depth);
    }
    return depth == 0 && lowest == 0;
}

std::string Solid::check () const
{
    std::string note;
    for (auto const& m : m_meshes) {
        const long asked = m.count->asked, bad = m.count->bad;
        if (!bad) { continue; }
        const std::string what = m.path + ": " + std::to_string(bad) + " of " + std::to_string(asked)
            + " sample lines enter the mesh without leaving it (holes or inward-facing triangles)";
        if (double(bad) > 1e-3 * double(asked)) { throw std::runtime_error(what + "; repair the STL first"); }
        note += "warning: " + what + "\n";
    }
    return note;
}
