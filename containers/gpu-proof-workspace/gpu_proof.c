/* GPU proof without any NVIDIA software inside: the driver library already installed on the
 * host (libcuda.so.1, injected by the container runtime) is opened at run time, and the
 * kernel below is written by hand in PTX. No NVIDIA header, compiler or runtime is used. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

enum { COUNT = 1 << 22, GROUP = 256 };
typedef unsigned long long device_ptr;

static const char KERNEL[] =
  ".version 6.0\n.target sm_30\n.address_size 64\n"
  ".visible .entry vector_fma(.param .u64 values, .param .u32 count) {\n"
  "  .reg .pred %p<2>; .reg .f32 %f<3>; .reg .b32 %r<6>; .reg .b64 %d<5>;\n"
  "  ld.param.u64 %d1, [values];\n"
  "  ld.param.u32 %r1, [count];\n"
  "  mov.u32 %r2, %ctaid.x;\n"
  "  mov.u32 %r3, %ntid.x;\n"
  "  mov.u32 %r4, %tid.x;\n"
  "  mad.lo.s32 %r5, %r2, %r3, %r4;\n"
  "  setp.ge.s32 %p1, %r5, %r1;\n"
  "  @%p1 bra done;\n"
  "  cvta.to.global.u64 %d2, %d1;\n"
  "  mul.wide.s32 %d3, %r5, 4;\n"
  "  add.s64 %d4, %d2, %d3;\n"
  "  ld.global.f32 %f1, [%d4];\n"
  "  fma.rn.f32 %f2, %f1, 0f3F800008, 0f358637BD;\n" /* 1.000001f, 0.000001f */
  "  st.global.f32 [%d4], %f2;\n"
  "done:\n  ret;\n}\n";

static void fail(const char *code) {
  fprintf(stderr, "%s\n", code);
  exit(2);
}

static void *symbol(void *library, const char *name) {
  void *address = dlsym(library, name);
  if (!address) fail("gpu_driver_incompatible");
  return address;
}

static double now(void) {
  struct timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return (double)t.tv_sec + (double)t.tv_nsec / 1e9;
}

int main(int argc, char **argv) {
  int duration = 60;
  if (argc == 3 && strcmp(argv[1], "--duration-seconds") == 0) duration = atoi(argv[2]);
  if (duration < 30 || duration > 600) fail("invalid_duration");

  void *lib = dlopen("libcuda.so.1", RTLD_NOW);
  if (!lib) fail("gpu_unavailable");
  int (*init)(unsigned) = symbol(lib, "cuInit");
  int (*device_count)(int *) = symbol(lib, "cuDeviceGetCount");
  int (*device_get)(int *, int) = symbol(lib, "cuDeviceGet");
  int (*device_name)(char *, int, int) = symbol(lib, "cuDeviceGetName");
  int (*context_create)(void **, unsigned, int) = symbol(lib, "cuCtxCreate_v2");
  int (*module_load)(void **, const void *) = symbol(lib, "cuModuleLoadData");
  int (*get_function)(void **, void *, const char *) = symbol(lib, "cuModuleGetFunction");
  int (*allocate)(device_ptr *, size_t) = symbol(lib, "cuMemAlloc_v2");
  int (*fill)(device_ptr, unsigned, size_t) = symbol(lib, "cuMemsetD32_v2");
  int (*launch)(void *, unsigned, unsigned, unsigned, unsigned, unsigned, unsigned, unsigned,
                void *, void **, void **) = symbol(lib, "cuLaunchKernel");
  int (*synchronize)(void) = symbol(lib, "cuCtxSynchronize");
  int (*copy_back)(void *, device_ptr, size_t) = symbol(lib, "cuMemcpyDtoH_v2");
  int (*release)(device_ptr) = symbol(lib, "cuMemFree_v2");

  int devices = 0, device = 0;
  if (init(0) || device_count(&devices) || devices < 1 || device_get(&device, 0)) fail("gpu_unavailable");
  char name[121] = {0};
  if (device_name(name, (int)sizeof name, device)) fail("gpu_properties_unavailable");
  void *context = NULL, *module = NULL, *function = NULL;
  if (context_create(&context, 0, device)) fail("gpu_context_failed");
  if (module_load(&module, KERNEL) || get_function(&function, module, "vector_fma")) fail("gpu_kernel_load_failed");
  device_ptr values = 0;
  if (allocate(&values, COUNT * sizeof(float))) fail("gpu_allocation_failed");
  if (fill(values, 0, COUNT)) fail("gpu_initialization_failed");

  int count = COUNT, last_report = 0;
  void *parameters[] = { &values, &count };
  long long iterations = 0;
  float expected = 0.0f;
  const double started = now();
  for (;;) {
    if (launch(function, COUNT / GROUP, 1, 1, GROUP, 1, 1, 0, NULL, parameters, NULL)) fail("gpu_kernel_failed");
    if (synchronize()) fail("gpu_sync_failed");
    expected = fmaf(expected, 1.000001f, 0.000001f);
    ++iterations;
    const int elapsed = (int)(now() - started);
    if (elapsed >= last_report + 5) {
      last_report = elapsed;
      printf("{\"schemaVersion\":1,\"type\":\"sample\",\"elapsedSeconds\":%d,\"iterations\":%lld}\n", elapsed, iterations);
      fflush(stdout);
    }
    if (elapsed >= duration) break;
  }

  /* The card must have really computed: every value is compared with the processor's. */
  float *result = malloc(COUNT * sizeof(float));
  if (!result || copy_back(result, values, COUNT * sizeof(float))) fail("gpu_readback_failed");
  for (int i = 0; i < COUNT; ++i) if (memcmp(&result[i], &expected, sizeof expected)) fail("gpu_result_mismatch");
  free(result);
  release(values);
  printf("{\"schemaVersion\":1,\"type\":\"result\",\"gpuDetected\":true,\"durationSeconds\":%d,\"iterations\":%lld,\"device\":\"%.120s\"}\n", duration, iterations, name);
  return 0;
}
