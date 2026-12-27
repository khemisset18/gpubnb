/* GPUbnb first approved batch operation: exact element-wise integer addition.
 * Uses the host-driver interface and PTX, without bundling NVIDIA software. */
#include <dlfcn.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum { MAX_VALUES = 4096, MAX_ABS = 1000000, BLOCK = 128 };
typedef unsigned long long DevicePtr;
static const char PTX[] =
  ".version 6.0\n.target sm_30\n.address_size 64\n"
  ".visible .entry add_i32(.param .u64 a,.param .u64 b,.param .u64 out,.param .u32 n) {\n"
  " .reg .pred p; .reg .b32 i,t,x,y,z,nv; .reg .b64 ap,bp,op,off;\n"
  " mov.u32 i,%ctaid.x; mov.u32 t,%ntid.x; mul.lo.u32 i,i,t;\n"
  " mov.u32 t,%tid.x; add.u32 i,i,t; ld.param.u32 nv,[n];\n"
  " setp.ge.u32 p,i,nv; @p bra done; mul.wide.u32 off,i,4;\n"
  " ld.param.u64 ap,[a]; ld.param.u64 bp,[b]; ld.param.u64 op,[out];\n"
  " add.u64 ap,ap,off; add.u64 bp,bp,off; add.u64 op,op,off;\n"
  " ld.global.s32 x,[ap]; ld.global.s32 y,[bp]; add.s32 z,x,y; st.global.s32 [op],z;\n"
  " done: ret; }\n";

static void fail(const char *code) {
  fprintf(stderr,"%s\n",code);
  exit(2);
}
static void *symbol(void *lib,const char *name) {
  void *p=dlsym(lib,name);
  if(!p) fail("driver_incompatible");
  return p;
}
static int read_value(int lower,int upper) {
  char token[24];
  if(scanf("%23s",token)!=1 || strlen(token)==23) fail("invalid_batch_input");
  char *end=NULL;
  errno=0;
  long value=strtol(token,&end,10);
  if(errno||end==token||*end||value<lower||value>upper) fail("invalid_batch_input");
  return (int)value;
}
int main(int argc,char **argv) {
  if(argc!=2||strcmp(argv[1],"vector-add-i32")) fail("operation_not_supported");
  int n=read_value(1,MAX_VALUES),a[MAX_VALUES],b[MAX_VALUES],out[MAX_VALUES];
  for(int i=0;i<n;++i) a[i]=read_value(-MAX_ABS,MAX_ABS);
  for(int i=0;i<n;++i) b[i]=read_value(-MAX_ABS,MAX_ABS);
  char more;
  if(scanf(" %c",&more)!=EOF||ferror(stdin)) fail("invalid_batch_input");
  void *lib=dlopen("libcuda.so.1",RTLD_NOW);
  if(!lib) fail("gpu_unavailable");
  int (*init)(unsigned)=symbol(lib,"cuInit");
  int (*count)(int *)=symbol(lib,"cuDeviceGetCount");
  int (*get)(int *,int)=symbol(lib,"cuDeviceGet");
  int (*ctx_create)(void **,unsigned,int)=symbol(lib,"cuCtxCreate_v2");
  int (*ctx_destroy)(void *)=symbol(lib,"cuCtxDestroy_v2");
  int (*module_load)(void **,const void *)=symbol(lib,"cuModuleLoadData");
  int (*function_get)(void **,void *,const char *)=symbol(lib,"cuModuleGetFunction");
  int (*alloc)(DevicePtr *,size_t)=symbol(lib,"cuMemAlloc_v2");
  int (*free_device)(DevicePtr)=symbol(lib,"cuMemFree_v2");
  int (*copy_in)(DevicePtr,const void *,size_t)=symbol(lib,"cuMemcpyHtoD_v2");
  int (*copy_out)(void *,DevicePtr,size_t)=symbol(lib,"cuMemcpyDtoH_v2");
  int (*launch)(void *,unsigned,unsigned,unsigned,unsigned,unsigned,unsigned,unsigned,
                void *,void **,void **)=symbol(lib,"cuLaunchKernel");
  int (*wait_gpu)(void)=symbol(lib,"cuCtxSynchronize");

  int device=0,devices=0;
  void *context=NULL,*module=NULL,*kernel=NULL;
  DevicePtr da=0,db=0,dr=0;
  size_t bytes=(size_t)n*sizeof(int);
  if(init(0)||count(&devices)||devices!=1||get(&device,0)) fail("expected_one_gpu");
  if(ctx_create(&context,0,device)||module_load(&module,PTX)||function_get(&kernel,module,"add_i32"))
    fail("gpu_setup_failed");
  if(alloc(&da,bytes)||alloc(&db,bytes)||alloc(&dr,bytes)||copy_in(da,a,bytes)||copy_in(db,b,bytes))
    fail("gpu_transfer_failed");
  void *params[]={&da,&db,&dr,&n};
  if(launch(kernel,(unsigned)(n+BLOCK-1)/BLOCK,1,1,BLOCK,1,1,0,NULL,params,NULL) ||
     wait_gpu()||copy_out(out,dr,bytes)) fail("gpu_compute_failed");
  for(int i=0;i<n;++i) if(out[i]!=a[i]+b[i]) fail("gpu_result_mismatch");
  if(free_device(da)||free_device(db)||free_device(dr)||ctx_destroy(context)) fail("gpu_cleanup_failed");
  printf("{\"schemaVersion\":1,\"operation\":\"vector-add-i32\",\"elements\":%d,\"gpuMemoryBytes\":%zu,\"values\":[",n,bytes*3);
  for(int i=0;i<n;++i) printf("%s%d",i?",":"",out[i]);
  puts("]}");
  return ferror(stdout)?2:0;
}
