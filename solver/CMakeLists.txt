cmake_minimum_required(VERSION 3.25)

project(ssim_solver LANGUAGES CXX)

if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Release CACHE STRING "Build type" FORCE)
endif()

set(AMReX_GPU_BACKEND NONE CACHE STRING "NONE for CPU, CUDA for NVIDIA GPUs")
option(AMReX_OMP "OpenMP threading (CPU builds)" ON)
option(AMReX_MPI "MPI" OFF)

set(AMReX_SPACEDIM 3)
set(AMReX_PRECISION DOUBLE)
set(AMReX_EB ON)
set(AMReX_FORTRAN OFF)
set(AMReX_LINEAR_SOLVERS OFF)
set(AMReX_PARTICLES OFF)

include(FetchContent)

# Pinned by commit because a tag can be moved.
FetchContent_Declare(
  amrex
  GIT_REPOSITORY https://github.com/AMReX-Codes/amrex.git
  GIT_TAG db5d6cd20249c0a559d10361e5b5c05d45b3e9eb # 26.12
)
FetchContent_MakeAvailable(amrex)
