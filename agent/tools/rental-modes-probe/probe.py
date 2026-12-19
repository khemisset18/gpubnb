import os, numpy as np, pyopencl as cl
ctx = cl.Context(cl.get_platforms()[0].get_devices())
q = cl.CommandQueue(ctx)
a = np.arange(1 << 20, dtype=np.float32)
mf = cl.mem_flags
ab = cl.Buffer(ctx, mf.READ_ONLY | mf.COPY_HOST_PTR, hostbuf=a)
ob = cl.Buffer(ctx, mf.WRITE_ONLY, a.nbytes)
prg = cl.Program(ctx, "__kernel void k(__global const float*a,__global float*o){int i=get_global_id(0);o[i]=a[i]*2.0f+1.0f;}").build()
prg.k(q, a.shape, None, ab, ob)
o = np.empty_like(a); cl.enqueue_copy(q, o, ob)
assert np.allclose(o, a * 2 + 1)
caps = [l for l in open("/proc/self/status") if l.startswith(("CapEff", "NoNewPrivs"))]
print("platform", cl.get_platforms()[0].name, "device", ctx.devices[0].name.strip())
print("uid", os.getuid(), "ok 1048576 elements", *[c.strip() for c in caps])
