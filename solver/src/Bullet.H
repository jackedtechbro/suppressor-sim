#pragma once
#include <vector>

// A body of revolution on the z axis. It follows the samples t, z, v; a free one moves by the gas alone after the last. SI units.
struct Bullet {
    bool active = false;
    std::vector<double> s, r;
    std::vector<double> t, z, v;
    double r_max = 0, length = 0;
    // Radians per metre of travel from the rifling, positive for a right-hand twist, plus any fixed spin in rad/s.
    double twist = 0, extra_spin = 0;
    // free: the gas moves it once released. It was at z0 with speed v0 at time t0.
    bool free = false, released = false;
    double mass = 0, t0 = 0, z0 = 0, v0 = 0;

    void set_outline (std::vector<double> const& s_, std::vector<double> const& r_);
    double base (double time) const;
    double speed (double time) const;
    // The spin stays what the rifling gave it.
    double spin (double time) const { return twist * (released ? v.back() : speed(time)) + extra_spin; }
    // Ends a step at `time`, over which the gas gave it `impulse` along z.
    void push (double time, double impulse);
    // Axial range [s0, s1] covered at radius rr; false when the line misses the body.
    bool span (double rr, double& s0, double& s1) const;
};
