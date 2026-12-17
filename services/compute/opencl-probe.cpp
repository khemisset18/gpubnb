#define CL_HPP_TARGET_OPENCL_VERSION 120
#define CL_HPP_MINIMUM_OPENCL_VERSION 120
#define CL_HPP_ENABLE_EXCEPTIONS
#include <CL/opencl.hpp>

#include <charconv>
#include <cstddef>
#include <iostream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

namespace {

constexpr std::size_t elements = 1 << 20;
constexpr auto source = R"CLC(
    __kernel void vector_add(__global const float *left,
                             __global const float *right,
                             __global float *result) {
        size_t index = get_global_id(0);
        result[index] = left[index] + right[index];
    }
)CLC";

std::vector<cl::Device> available_devices(cl_device_type type) {
    std::vector<cl::Platform> platforms;
    cl::Platform::get(&platforms);
    std::vector<cl::Device> available;
    for (const auto& platform : platforms) {
        std::vector<cl::Device> devices;
        try {
            platform.getDevices(type, &devices);
        } catch (const cl::Error& error) {
            if (error.err() == CL_DEVICE_NOT_FOUND) {
                continue;
            }
            throw;
        }
        for (const auto& device : devices) {
            if (device.getInfo<CL_DEVICE_AVAILABLE>() && device.getInfo<CL_DEVICE_COMPILER_AVAILABLE>()) {
                available.push_back(device);
            }
        }
    }
    return available;
}

void run_probe(const cl::Device& device) {
    std::vector<float> left(elements), right(elements), result(elements);
    for (std::size_t index = 0; index < elements; ++index) {
        left[index] = static_cast<float>(index % 127);
        right[index] = static_cast<float>(index % 71);
    }

    cl::Context context(device);
    cl::Program program(context, source);
    try {
        program.build(std::vector<cl::Device>{device}, "-cl-std=CL1.2");
    } catch (const cl::Error&) {
        std::cerr << program.getBuildInfo<CL_PROGRAM_BUILD_LOG>(device) << '\n';
        throw;
    }
    constexpr auto bytes = elements * sizeof(float);
    cl::CommandQueue queue(context, device, CL_QUEUE_PROFILING_ENABLE);
    cl::Buffer left_buffer(context, CL_MEM_READ_ONLY | CL_MEM_COPY_HOST_PTR, bytes, left.data());
    cl::Buffer right_buffer(context, CL_MEM_READ_ONLY | CL_MEM_COPY_HOST_PTR, bytes, right.data());
    cl::Buffer output_buffer(context, CL_MEM_WRITE_ONLY, bytes);
    cl::Kernel kernel(program, "vector_add");
    kernel.setArg(0, left_buffer);
    kernel.setArg(1, right_buffer);
    kernel.setArg(2, output_buffer);
    cl::Event execution;
    queue.enqueueNDRangeKernel(kernel, cl::NullRange, cl::NDRange(elements), cl::NullRange, nullptr, &execution);
    queue.enqueueReadBuffer(output_buffer, CL_TRUE, 0, bytes, result.data());

    for (std::size_t index = 0; index < elements; ++index) {
        if (result[index] != left[index] + right[index]) {
            throw std::runtime_error("OpenCL result mismatch at element " + std::to_string(index));
        }
    }
    const auto start = execution.getProfilingInfo<CL_PROFILING_COMMAND_START>();
    const auto end = execution.getProfilingInfo<CL_PROFILING_COMMAND_END>();
    if (end < start) {
        throw std::runtime_error("OpenCL returned an invalid profiling interval");
    }

    const auto type = device.getInfo<CL_DEVICE_TYPE>();
    std::cout << "backend=" << ((type & CL_DEVICE_TYPE_GPU) ? "opencl-gpu" : "opencl-cpu")
              << "\ndevice=" << device.getInfo<CL_DEVICE_NAME>()
              << "\nvendor=" << device.getInfo<CL_DEVICE_VENDOR>()
              << "\ndriver=" << device.getInfo<CL_DRIVER_VERSION>()
              << "\nreported_device_memory_bytes=" << device.getInfo<CL_DEVICE_GLOBAL_MEM_SIZE>()
              << "\nverified_elements=" << elements
              << "\nkernel_duration_ns=" << end - start << '\n';
}

}  // namespace

int main(int argc, char** argv) {
    const std::string_view mode = argc > 1 ? argv[1] : "";
    std::size_t index = 0;
    if (argc > 3 || (mode != "auto" && mode != "cpu" && mode != "gpu")) {
        std::cerr << "Usage: opencl-probe auto|cpu|gpu [device-index]\n";
        return 2;
    }
    if (argc == 3) {
        const std::string_view argument = argv[2];
        const auto [end, error] = std::from_chars(argument.data(), argument.data() + argument.size(), index);
        if (error != std::errc{} || end != argument.data() + argument.size()) {
            std::cerr << "The device index must be a nonnegative integer\n";
            return 2;
        }
    }

    try {
        auto devices = available_devices(mode == "cpu" ? CL_DEVICE_TYPE_CPU : CL_DEVICE_TYPE_GPU);
        if (devices.empty() && mode == "auto") {
            devices = available_devices(CL_DEVICE_TYPE_CPU);
        }
        if (index >= devices.size()) {
            std::cerr << "No available OpenCL compiler for requested device index " << index << '\n';
            return 1;
        }
        run_probe(devices[index]);
    } catch (const cl::Error& error) {
        std::cerr << error.what() << " failed with OpenCL status " << error.err() << '\n';
        return 1;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
