#pragma once
#include <vector>

// A body of revolution on the z axis with prescribed motion along it. SI units.
struct Bullet {
    bool active = false;
    std::vector<double> s, r;
    std::vector<double> t, z, v;
    double r_max = 0, length = 0;

    void set_outline (std::vector<double> const& s_, std::vector<double> const& r_);
    double base (double time) const;
    double speed (double time) const;
    // Axial range [s0, s1] covered at radius rr; false when the line misses the body.
    bool span (double rr, double& s0, double& s1) const;
};
