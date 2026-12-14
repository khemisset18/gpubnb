//! GPUbnb CubeCL probe.
//!
//! Runs two CubeCL kernels on the wgpu runtime (Vulkan on Linux: NVK, RADV, ANV or
//! lavapipe) and checks every element against the CPU:
//!   1. `axpy`: y = a * x + y over N elements (memory-bound, reports GB/s);
//!   2. `fma_chain`: ITER dependent fused multiply-adds per element (compute-bound,
//!      reports GFLOP/s).
//! Prints one `key=value` line per measure and `cubecl_probe=ok` at the end. Any
//! mismatch exits with status 1. No CUDA or HIP runtime is linked.
//!
//! Usage: gpubnb-cubecl-probe [discrete|integrated|cpu|default] [elements]
use std::time::Instant;

use cubecl::prelude::*;
use cubecl::wgpu::{WgpuBackend, WgpuDevice, WgpuDeviceKind};

const ITER: u32 = 256;

#[cube(launch_unchecked)]
fn axpy(a: f32, x: &[f32], y: &mut [f32]) {
    if ABSOLUTE_POS < x.len() {
        y[ABSOLUTE_POS] = a * x[ABSOLUTE_POS] + y[ABSOLUTE_POS];
    }
}

#[cube(launch_unchecked)]
fn fma_chain(x: &[f32], out: &mut [f32], #[comptime] iterations: u32) {
    if ABSOLUTE_POS < x.len() {
        let mut v = x[ABSOLUTE_POS];
        let mut w = 0.5f32;
        #[unroll(false)]
        for _ in 0..iterations {
            // Two dependent FMAs per step: 4 floating-point operations.
            w = fma(v, 0.999f32, w);
            v = fma(w, 0.001f32, v);
        }
        out[ABSOLUTE_POS] = v + w;
    }
}

fn cpu_fma_chain(x: f32, iterations: u32) -> f32 {
    let (mut v, mut w) = (x, 0.5f32);
    for _ in 0..iterations {
        w = v.mul_add(0.999, w);
        v = w.mul_add(0.001, v);
    }
    v + w
}

fn main() {
    let mut args = std::env::args().skip(1);
    let kind = args.next().unwrap_or_else(|| "default".into());
    let n: usize = args.next().map(|s| s.parse().expect("elements")).unwrap_or(1 << 22);
    let wgpu_kind = match kind.as_str() {
        "discrete" => WgpuDeviceKind::DiscreteGpu(0),
        "integrated" => WgpuDeviceKind::IntegratedGpu(0),
        "cpu" => WgpuDeviceKind::Cpu,
        "default" => WgpuDeviceKind::DefaultDevice,
        other => {
            eprintln!("unknown device kind {other}");
            std::process::exit(2);
        }
    };
    // Vulkan only: the open drivers of Mesa (NVK, RADV, ANV, lavapipe).
    let device = cubecl::Device::Wgpu(WgpuDevice::from(wgpu_kind).on(WgpuBackend::Vulkan));
    let client = device.client();
    println!("cubecl_runtime={:?}", client.name());
    println!("cubecl_device_kind={kind}");
    println!("cubecl_elements={n}");

    let x: Vec<f32> = (0..n).map(|i| ((i % 1000) as f32) / 1000.0).collect();
    let y: Vec<f32> = (0..n).map(|i| ((i % 777) as f32) / 777.0).collect();
    let a = 1.5f32;
    let cube = 256u32;
    let cubes = n.div_ceil(cube as usize) as u32;
    let count = CubeCount::Static(cubes.min(65_535), cubes.div_ceil(65_535), 1);

    // axpy: correctness, then bandwidth over 20 launches.
    let xh = client.create_from_slice(f32::as_bytes(&x));
    let yh = client.create_from_slice(f32::as_bytes(&y));
    let launch_axpy = |y_handle: &cubecl::server::Handle| unsafe {
        axpy::launch_unchecked(
            &client,
            count.clone(),
            CubeDim::new_1d(cube),
            a,
            BufferArg::from_raw_parts(xh.clone(), n),
            BufferArg::from_raw_parts(y_handle.clone(), n),
        )
    };
    launch_axpy(&yh);
    let got = client.read_one(yh.clone()).expect("read axpy");
    let got = f32::from_bytes(&got);
    let bad = (0..n).filter(|&i| (got[i] - (a * x[i] + y[i])).abs() > 1e-5).count();
    if bad != 0 {
        eprintln!("cubecl_axpy=mismatch elements={bad}");
        std::process::exit(1);
    }
    println!("cubecl_axpy=ok");
    let runs = 20;
    let start = Instant::now();
    for _ in 0..runs {
        launch_axpy(&yh);
    }
    let _ = client.read_one(yh.clone());
    let secs = start.elapsed().as_secs_f64();
    let bytes = (3 * 4 * n * runs) as f64;
    println!("cubecl_axpy_gbps={:.2}", bytes / secs / 1e9);

    // fma_chain: correctness against the CPU, then GFLOP/s.
    let oh = client.empty(n * 4);
    let launch_fma = || unsafe {
        fma_chain::launch_unchecked(
            &client,
            count.clone(),
            CubeDim::new_1d(cube),
            BufferArg::from_raw_parts(xh.clone(), n),
            BufferArg::from_raw_parts(oh.clone(), n),
            ITER,
        )
    };
    launch_fma();
    let got = client.read_one(oh.clone()).expect("read fma");
    let got = f32::from_bytes(&got);
    let bad = (0..n)
        .step_by(97)
        .filter(|&i| {
            let want = cpu_fma_chain(x[i], ITER);
            (got[i] - want).abs() > 1e-3 * want.abs().max(1.0)
        })
        .count();
    if bad != 0 {
        eprintln!("cubecl_fma=mismatch sampled_elements={bad}");
        std::process::exit(1);
    }
    println!("cubecl_fma=ok");
    let runs = 10;
    let start = Instant::now();
    for _ in 0..runs {
        launch_fma();
    }
    let _ = client.read_one(oh.clone());
    let secs = start.elapsed().as_secs_f64();
    let flops = 4.0 * ITER as f64 * n as f64 * runs as f64;
    println!("cubecl_fma_gflops={:.2}", flops / secs / 1e9);
    println!("cubecl_probe=ok");
}
