#include "Solver.H"
#include <AMReX.H>
#include <cstdio>
#include <exception>

int main (int argc, char* argv[])
{
    amrex::Initialize(argc, argv);
    int status = 0;
    try {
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
