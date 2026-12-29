#pragma once
#include <AMReX_REAL.H>
#include <AMReX_Extension.H>
#include <AMReX_GpuQualifiers.H>
#include <cmath>

// A is the mass fraction of air that began outside the can. It rides along and nothing else may depend on it.
enum Cons { URHO = 0, UMX, UMY, UMZ, UE, UY, UK, UEPS, UA };
enum Prim { QRHO = 0, QU, QV, QW, QP, QY, QK, QEPS, QA };
inline constexpr int NCONS = 9, NPRIM = 9;

// Air (ideal) mixed with propellant gas (Noble-Abel); Y is the propellant mass fraction.
struct Eos {
    amrex::Real gamma_air = 1.4, R_air = 287.05;
    amrex::Real gamma_gas = 1.4, R_gas = 287.05, b_gas = 0.0;

    struct Mix { amrex::Real cv, R, gm1, b; };

    AMREX_GPU_HOST_DEVICE AMREX_FORCE_INLINE
    Mix mix (amrex::Real Y) const noexcept {
        const amrex::Real cv = (1 - Y) * R_air / (gamma_air - 1) + Y * R_gas / (gamma_gas - 1);
        const amrex::Real R = (1 - Y) * R_air + Y * R_gas;
        return {cv, R, R / cv, Y * b_gas};
    }
    AMREX_GPU_HOST_DEVICE AMREX_FORCE_INLINE
    amrex::Real rho_e (amrex::Real rho, amrex::Real p, amrex::Real Y) const noexcept {
        const Mix m = mix(Y);
        return p * (1 - m.b * rho) / m.gm1;
    }
    AMREX_GPU_HOST_DEVICE AMREX_FORCE_INLINE
    amrex::Real pressure (amrex::Real rho, amrex::Real rhoe, amrex::Real Y) const noexcept {
        const Mix m = mix(Y);
        return m.gm1 * rhoe / (1 - m.b * rho);
    }
    AMREX_GPU_HOST_DEVICE AMREX_FORCE_INLINE
    amrex::Real rho_pT (amrex::Real p, amrex::Real T, amrex::Real Y) const noexcept {
        const Mix m = mix(Y);
        return p / (m.R * T + m.b * p);
    }
    AMREX_GPU_HOST_DEVICE AMREX_FORCE_INLINE
    amrex::Real temperature (amrex::Real rho, amrex::Real p, amrex::Real Y) const noexcept {
        const Mix m = mix(Y);
        return p * (1 - m.b * rho) / (rho * m.R);
    }
    AMREX_GPU_HOST_DEVICE AMREX_FORCE_INLINE
    amrex::Real gamma (amrex::Real Y) const noexcept { return 1 + mix(Y).gm1; }
    AMREX_GPU_HOST_DEVICE AMREX_FORCE_INLINE
    amrex::Real sound2 (amrex::Real rho, amrex::Real p, amrex::Real Y) const noexcept {
        const Mix m = mix(Y);
        return (1 + m.gm1) * p / (rho * (1 - m.b * rho));
    }
};
