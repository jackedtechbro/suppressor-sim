#pragma once
#include "Bullet.H"
#include "Eos.H"
#include "Json.H"
#include "Solid.H"
#include "Turbulence.H"
#include <AMReX_AmrMesh.H>
#include <AMReX_MultiFab.H>
#include <AMReX_iMultiFab.H>
#include <cstdint>
#include <fstream>
#include <memory>

// Axis-aligned box, z cylinder (radius, z0, z1 and an optional inner radius) or sphere, used for refinement zones and initial regions.
struct Shape {
    enum Kind { Box, Cyl, Sphere } kind = Box;
    std::vector<amrex::Real> v;
    bool contains (amrex::Real x, amrex::Real y, amrex::Real z, amrex::Real pad = 0) const;
    static Shape parse (std::string const& prefix);
};

class Solver : public amrex::AmrMesh {
public:
    Solver ();
    void init ();
    void run ();

private:
    // Sub-cells per cell edge used to measure volumes and face openings.
    static constexpr int NS = 8;
    using BitFab = amrex::BaseFab<std::uint64_t>;

    struct Level {
        amrex::MultiFab U, Q, V0, V1, N, rate;
        amrex::Array<amrex::MultiFab, 3> ap, flux;
        amrex::iMultiFab mask, nb;
        std::unique_ptr<amrex::FabArray<BitFab>> bits;
        amrex::LayoutData<int> cut;
        std::vector<std::array<double, 2>> span;
        int span_half = 0;
    };
    struct Probe { std::string name; amrex::RealVect x; int lev = -1, box = -1; amrex::IntVect iv; };
    struct Region { Shape shape; amrex::Real p, rho, u, v, w0, w1, Y; };

    void ErrorEst (int lev, amrex::TagBoxArray& tags, amrex::Real time, int ngrow) override;
    void MakeNewLevelFromScratch (int lev, amrex::Real time, amrex::BoxArray const& ba,
                                  amrex::DistributionMapping const& dm) override;

    void read_handoff (std::string const& path);
    void build_masks ();
    void build_static_geometry (int lev);
    void move_geometry (int lev, amrex::Real t0, amrex::Real t1);
    void measure_static (int lev, int box, amrex::Box const& cells);
    void build_neighborhoods (int lev, int box, amrex::Box const& cells);
    void sync_apertures ();
    amrex::Box tube_box (int lev, amrex::Real t0, amrex::Real t1) const;

    void init_state ();
    void fill_ghosts (int lev, amrex::MultiFab& U);
    void apply_bc (amrex::MultiFab& mf, amrex::Geometry const& g) const;
    void euler_step (amrex::Real dt, bool hancock);
    void compute_flux (int lev, amrex::Real dt, bool hancock);
    void update (int lev, amrex::Real dt);
    void react (int lev, amrex::Real dt);
    void average_down ();
    amrex::Real compute_dt ();
    void advance (amrex::Real dt);

    struct Totals { double mass = 0, energy = 0, mz = 0, gas = 0, above = 0; };
    Totals totals () const;
    double plane_flow () const;
    void locate_probes ();
    void write_probes ();
    void write_diag (amrex::Real dt);
    void write_slice ();
    void write_field ();
    void write_checkpoint ();
    void read_checkpoint ();

    std::vector<Level> m_lev;
    Eos m_eos;
    Turb m_turb;
    Solid m_solid;
    Bullet m_bullet;
    std::vector<Probe> m_probes;
    std::vector<Region> m_regions;
    std::vector<std::pair<Shape, int>> m_zones;

    amrex::Array<std::string, 3> m_bc_lo, m_bc_hi;
    amrex::Real m_amb[NCONS], m_inflow[NCONS], m_inflow_r = 0;
    amrex::Real m_p0 = 101325, m_T0 = 300, m_Y0 = 0;
    amrex::Real m_rho_min = 1e-6, m_p_min = 1.0;

    Json m_handoff;
    bool m_has_handoff = false;
    amrex::Real m_muzzle_z = 0, m_bore_r = 0;

    amrex::Real m_time = 0, m_stop = 0, m_cfl = 0.5, m_slice_dt = -1, m_plane_z = 0, m_wall_limit = -1;
    int m_max_step = 1000000000, m_diag_int = 100, m_limiter = 1, m_step = 0, m_nslice = 0;
    // Compact 3D output: every m_field_dt up to m_field_switch, then every m_field_dt_late.
    std::vector<amrex::Real> m_field_box;
    amrex::Real m_field_dt = 4e-5, m_field_dt_late = 2.5e-4, m_field_switch = 1e-3;
    int m_field_level = 0, m_nfield = 0;
    bool m_rk2 = false, m_hll = false, m_still = false;
    // Wall seconds between checkpoints; run.restart continues from the one in run.out.
    amrex::Real m_chk_wall = 600;
    bool m_restart = false;
    double m_next_slice = 0, m_next_field = 0;
    amrex::Real m_last_dt = 0;
    long m_fixes = 0;
    std::string m_out = "runs/out";
    std::ofstream m_probe_file, m_diag_file;
};
