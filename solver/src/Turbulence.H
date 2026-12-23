#pragma once
#include "Kernels.H"

// k-epsilon model for free-shear mixing, with Sarkar's compressibility correction. Walls are slip walls,
// so they produce no turbulence. The total energy includes k, which keeps energy exactly conserved.
struct Turb {
    bool on = false;
    amrex::Real c_mu = 0.09, c1 = 1.44, c2 = 1.92, sigma_k = 1.0, sigma_e = 1.3;
    amrex::Real prandtl = 0.7, schmidt = 0.7, sarkar = 1.0;
    // Ambient turbulence, then the intensity and length scale given to gas that starts or enters moving.
    amrex::Real k0 = 0.1, nut0 = 1e-5, intensity = 0.05, length = 6e-4;
    amrex::Real k_min = 1e-8, eps_min = 1e-8;

    AMREX_GPU_HOST_DEVICE AMREX_FORCE_INLINE
    void seed (amrex::Real* q) const noexcept {
        q[QK] = q[QEPS] = 0;
        if (!on) { return; }
        const amrex::Real s2 = q[QU]*q[QU] + q[QV]*q[QV] + q[QW]*q[QW];
        const amrex::Real k = 1.5 * intensity * intensity * s2;
        q[QK] = k0;
        q[QEPS] = c_mu * k0 * k0 / nut0;
        if (k > k0) {
            q[QK] = k;
            q[QEPS] = std::pow(c_mu, amrex::Real(0.75)) * k * std::sqrt(k) / length;
        }
    }
    // Eddy viscosity over density; the second bound keeps the shear stress below 0.31 k in fast strain.
    AMREX_GPU_HOST_DEVICE AMREX_FORCE_INLINE
    amrex::Real nut (amrex::Real k, amrex::Real eps, amrex::Real strain) const noexcept {
        const amrex::Real n = c_mu * k * k / amrex::max(eps, eps_min);
        return strain * n > 0.31 * k ? 0.31 * k / strain : n;
    }
    // Local change of k and eps over dt; gp is the squared rate that feeds production.
    AMREX_GPU_HOST_DEVICE AMREX_FORCE_INLINE
    void react (amrex::Real& k, amrex::Real& eps, amrex::Real gp, amrex::Real strain,
                amrex::Real c2s, amrex::Real dt) const noexcept {
        const amrex::Real p = nut(k, eps, strain) * gp;
        const amrex::Real w = eps / amrex::max(k, k_min);
        const amrex::Real kn = (k + dt * p) / (1 + dt * w * (1 + sarkar * 2 * k / c2s));
        const amrex::Real en = (eps + dt * c1 * w * p) / (1 + dt * c2 * w);
        k = amrex::max(kn, k_min);
        eps = amrex::max(en, eps_min);
    }
};
