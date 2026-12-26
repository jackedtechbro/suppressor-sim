#include "Bullet.H"
#include <algorithm>

void Bullet::set_outline (std::vector<double> const& s_, std::vector<double> const& r_)
{
    s = s_; r = r_;
    r_max = *std::max_element(r.begin(), r.end());
    length = s.back();
    active = true;
}

void Bullet::push (double time, double impulse)
{
    if (!free || time < t.back()) { return; }
    z0 = base(time);
    v0 = released ? v0 + impulse / mass : v.back();
    t0 = time;
    released = true;
}

double Bullet::base (double time) const
{
    if (released) { return z0 + v0 * (time - t0); }
    if (time <= t.front()) { return z.front() + v.front() * (time - t.front()); }
    if (time >= t.back()) { return z.back() + v.back() * (time - t.back()); }
    const auto i = std::size_t(std::upper_bound(t.begin(), t.end(), time) - t.begin()) - 1;
    const double h = t[i+1] - t[i], x = (time - t[i]) / h;
    return z[i] * (1 + 2*x) * (1-x)*(1-x) + h * v[i] * x * (1-x)*(1-x)
         + z[i+1] * x*x * (3 - 2*x) + h * v[i+1] * x*x * (x - 1);
}

double Bullet::speed (double time) const
{
    if (released) { return v0; }
    if (time <= t.front()) { return v.front(); }
    if (time >= t.back()) { return v.back(); }
    const auto i = std::size_t(std::upper_bound(t.begin(), t.end(), time) - t.begin()) - 1;
    const double h = t[i+1] - t[i], x = (time - t[i]) / h;
    return 6 * x * (1-x) * (z[i+1] - z[i]) / h + v[i] * (1-x) * (1 - 3*x) + v[i+1] * x * (3*x - 2);
}

bool Bullet::span (double rr, double& s0, double& s1) const
{
    s0 = 1e30; s1 = -1e30;
    for (std::size_t i = 0; i + 1 < s.size(); ++i) {
        const double ra = r[i], rb = r[i+1];
        if (std::max(ra, rb) < rr) { continue; }
        double a = s[i], b = s[i+1];
        if (ra < rr) { a = s[i] + (s[i+1] - s[i]) * (rr - ra) / (rb - ra); }
        if (rb < rr) { b = s[i] + (s[i+1] - s[i]) * (rr - ra) / (rb - ra); }
        s0 = std::min(s0, a);
        s1 = std::max(s1, b);
    }
    return s1 > s0;
}
