#include <AMReX_ParmParse.H>
#include "Solver.H"
#include <AMReX.H>
#include <cstdio>
#include <exception>

int main (int argc, char* argv[])
{
    amrex::Initialize(argc, argv);
    int status = 0;
    try {
        // Each pass can only extend a level where the one below is already wide enough, so AMReX's default of 4 leaves long thin zones unfinished.
        int passes = 100;
        amrex::ParmParse("amr").queryAdd("max_grid_iterations", passes);
        Solver s;
        s.init();
        s.run();
    } catch (std::exception const& e) {
        std::fprintf(stderr, "ssim_solver: %s\n", e.what());
        status = 1;
    }
    amrex::Finalize();
    return status;
}
