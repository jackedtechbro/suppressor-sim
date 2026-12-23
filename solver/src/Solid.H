#pragma once
#include <array>
#include <atomic>
#include <memory>
#include <string>
#include <utility>
#include <vector>

using Intervals = std::vector<std::pair<double, double>>;

// Static solids, queried as the solid z-intervals along a vertical line. SI units.
class Solid {
public:
    void add_stl (std::string const& path, double scale);
    void add_sphere (double x, double y, double z, double r);
    // Solid where rin <= r < rout and z0 <= z < z1, around the z axis.
    void add_tube (double rin, double rout, double z0, double z1);
    bool empty () const { return m_meshes.empty() && m_spheres.empty() && m_tubes.empty(); }
    void column (double x, double y, Intervals& out) const;
    // Throws when too many sample lines enter a mesh without leaving it; returns a note about the few that did.
    std::string check () const;

private:
    struct Count { std::atomic<long> asked{0}, bad{0}; };
    struct Mesh {
        std::string path;
        std::unique_ptr<Count> count = std::make_unique<Count>();
        std::vector<std::array<float, 9>> tris;
        double x0, y0, x1, y1, h;
        int nx, ny;
        std::vector<int> start, items;
    };
    static bool cross (Mesh const& m, double px, double py, Intervals& out);
    std::vector<Mesh> m_meshes;
    std::vector<std::array<double, 4>> m_spheres, m_tubes;
};
