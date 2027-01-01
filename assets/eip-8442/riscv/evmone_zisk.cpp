// Runs one EVM bytecode in evmone, once, in the Zisk zkVM (or, with -DSP1,
// in the SP1 zkVM), and prints the result as evmone_run.cpp does:
//
//   status S gas_used G output HEX
//
// harness.py links this with a kernel's code for the evmone row of its Zisk
// and SP1 tables.  evmone-setup.sh builds it, once for each.
//
// Zisk runs bare RV64IMA: there is no operating system and no C library.
// So this file is also the little of a C and C++ library that evmone's
// interpreter calls: an allocator that never frees, the memory functions,
// and stubs for the tracing that vm.cpp can switch on and this never does.
#include <evmc/evmc.h>
#include <evmone/evmone.h>
#include <evmone/tracing.hpp>
#include <cstddef>
#include <cstdint>
#include <new>

extern "C" {
extern const unsigned char CODE[];
extern const unsigned long CODE_LEN;
extern const unsigned char CALLDATA[];
extern const unsigned long CALLDATA_LEN;
extern void (*__init_array_start[])();
extern void (*__init_array_end[])();
void zisk_start();
}

namespace
{
constexpr int64_t GAS = 10'000'000'000;

void out(const char* s, size_t n)
{
#ifdef SP1
    // SP1's WRITE: number 2 in t0, descriptor 1, buffer, length.
    register long t0 asm("t0") = 2;
    register long a0 asm("a0") = 1;
    register long a1 asm("a1") = reinterpret_cast<long>(s);
    register long a2 asm("a2") = static_cast<long>(n);
    asm volatile("ecall" : "+r"(a0), "+r"(t0) : "r"(a1), "r"(a2) : "memory");
#else
    auto* uart = reinterpret_cast<volatile unsigned char*>(0xa0400200);
    for (size_t i = 0; i < n; ++i)
        *uart = static_cast<unsigned char>(s[i]);
#endif
}

void out(const char* s)
{
    size_t n = 0;
    while (s[n] != 0)
        ++n;
    out(s, n);
}

void out(uint64_t v)
{
    char buf[20];
    size_t i = sizeof(buf);
    do
        buf[--i] = static_cast<char>('0' + v % 10);
    while ((v /= 10) != 0);
    out(buf + i, sizeof(buf) - i);
}

[[noreturn]] void halt(long status)
{
#ifdef SP1
    // SP1's halt: commit the digest of the (empty) public values and the
    // (zero) digest of deferred proofs, eight words each, then HALT.
    static const unsigned empty[8] = {0x42c4b0e3, 0x141cfc98, 0xc8f4fb9a, 0x24b96f99,
                                      0xe441ae27, 0x4c939b64, 0x1b9995a4, 0x55b85278};
    auto sys = [](long n, long a, long b) {
        register long t0 asm("t0") = n;
        register long a0 asm("a0") = a;
        register long a1 asm("a1") = b;
        asm volatile("ecall" : "+r"(a0), "+r"(t0) : "r"(a1) : "memory");
    };
    for (long i = 0; i < 8; ++i)
        sys(0x10, i, empty[i]);
    for (long i = 0; i < 8; ++i)
        sys(0x1A, i, 0);
    sys(0x00, status, 0);
#else
    register long a7 asm("a7") = 93;
    register long a0 asm("a0") = status;
    asm volatile("ecall" : : "r"(a7), "r"(a0));
#endif
    for (;;)
    {
    }
}

[[noreturn]] void die(const char* why)
{
    out(why);
    out("\n");
    halt(1);
}

// The allocator: blocks handed out in order from one array and never taken
// back.  A block's size is kept in the word before it, for realloc.
alignas(4096) unsigned char heap[64 << 20];
size_t heap_used = 0;

void* allocate(size_t size, size_t align)
{
    if (align < 16)
        align = 16;
    const auto at = (heap_used + sizeof(size_t) + align - 1) & ~(align - 1);
    if (size > sizeof(heap) || at > sizeof(heap) - size)
        die("evmone_zisk: out of memory");
    heap_used = at + size;
    __builtin_memcpy(heap + at - sizeof(size_t), &size, sizeof(size));
    return heap + at;
}
}  // namespace

extern "C" {
void* memcpy(void* to, const void* from, size_t n)
{
    auto* t = static_cast<unsigned char*>(to);
    auto* f = static_cast<const unsigned char*>(from);
    if (((reinterpret_cast<uintptr_t>(t) | reinterpret_cast<uintptr_t>(f)) & 7) == 0)
    {
        for (; n >= 8; n -= 8, t += 8, f += 8)
            *reinterpret_cast<uint64_t*>(t) = *reinterpret_cast<const uint64_t*>(f);
    }
    while (n-- != 0)
        *t++ = *f++;
    return to;
}

void* memmove(void* to, const void* from, size_t n)
{
    auto* t = static_cast<unsigned char*>(to);
    auto* f = static_cast<const unsigned char*>(from);
    if (t <= f || t >= f + n)
        return memcpy(to, from, n);
    while (n-- != 0)
        t[n] = f[n];
    return to;
}

void* memset(void* to, int c, size_t n)
{
    auto* t = static_cast<unsigned char*>(to);
    for (; n != 0 && (reinterpret_cast<uintptr_t>(t) & 7) != 0; --n)
        *t++ = static_cast<unsigned char>(c);
    const uint64_t w = 0x0101010101010101u * static_cast<unsigned char>(c);
    for (; n >= 8; n -= 8, t += 8)
        *reinterpret_cast<uint64_t*>(t) = w;
    while (n-- != 0)
        *t++ = static_cast<unsigned char>(c);
    return to;
}

int memcmp(const void* a, const void* b, size_t n)
{
    auto* p = static_cast<const unsigned char*>(a);
    auto* q = static_cast<const unsigned char*>(b);
    for (; n != 0; --n, ++p, ++q)
    {
        if (*p != *q)
            return *p - *q;
    }
    return 0;
}

int bcmp(const void* a, const void* b, size_t n)
{
    return memcmp(a, b, n);
}

size_t strlen(const char* s)
{
    size_t n = 0;
    while (s[n] != 0)
        ++n;
    return n;
}

void* malloc(size_t n)
{
    return allocate(n, 16);
}

void* aligned_alloc(size_t align, size_t n)
{
    return allocate(n, align);
}

void* calloc(size_t count, size_t n)
{
    return allocate(count * n, 16);  // the heap starts as zeros, and is not reused
}

void* realloc(void* p, size_t n)
{
    auto* q = allocate(n, 16);
    if (p != nullptr)
    {
        size_t old;
        __builtin_memcpy(&old, static_cast<unsigned char*>(p) - sizeof(old), sizeof(old));
        memcpy(q, p, old < n ? old : n);
    }
    return q;
}

void free(void*) {}

void abort()
{
    die("evmone_zisk: abort");
}

int __cxa_atexit(void (*)(void*), void*, void*)
{
    return 0;
}

[[noreturn]] void __cxa_pure_virtual()
{
    die("evmone_zisk: pure virtual call");
}

void* __dso_handle = nullptr;
}  // extern "C"

void* operator new(size_t n)
{
    return allocate(n, 16);
}
void* operator new[](size_t n)
{
    return allocate(n, 16);
}
void* operator new(size_t n, std::align_val_t a)
{
    return allocate(n, static_cast<size_t>(a));
}
void* operator new[](size_t n, std::align_val_t a)
{
    return allocate(n, static_cast<size_t>(a));
}
void operator delete(void*) noexcept {}
void operator delete[](void*) noexcept {}
void operator delete(void*, size_t) noexcept {}
void operator delete[](void*, size_t) noexcept {}
void operator delete(void*, std::align_val_t) noexcept {}
void operator delete[](void*, std::align_val_t) noexcept {}
void operator delete(void*, size_t, std::align_val_t) noexcept {}
void operator delete[](void*, size_t, std::align_val_t) noexcept {}

namespace std
{
[[noreturn]] void terminate() noexcept
{
    die("evmone_zisk: terminate");
}
inline namespace __1
{
[[noreturn]] void __libcpp_verbose_abort(const char* format, ...) noexcept
{
    die(format);
}
}  // namespace __1
}  // namespace std

// vm.cpp names the tracers and std::clog for its "trace" options, which
// this never sets.
char no_clog[8] asm("_ZNSt3__14clogE") = {};

namespace evmone
{
std::unique_ptr<Tracer> create_histogram_tracer(std::ostream&)
{
    return nullptr;
}
std::unique_ptr<Tracer> create_instruction_tracer(std::ostream&)
{
    return nullptr;
}
std::unique_ptr<Tracer> create_instruction_counter(std::string_view)
{
    return nullptr;
}
}  // namespace evmone

asm(".section .text.init, \"ax\"\n"
    ".globl _start\n"
    "_start:\n"
#ifdef SP1
    "\tli sp, 0x78000000\n"
#else
    "\tla sp, __zstack_top\n"
#endif
    "\tcall zisk_start\n"
    "1:\tj 1b\n"
    ".text\n");

void zisk_start()
{
    for (auto f = __init_array_start; f != __init_array_end; ++f)
        (*f)();

    auto* vm = evmc_create_evmone();
    static const evmc_host_interface host{};  // the kernels call nothing of the host
    evmc_message msg{};
    msg.kind = EVMC_CALL;
    msg.gas = GAS;
    msg.input_data = CALLDATA;
    msg.input_size = CALLDATA_LEN;
    const auto r =
        vm->execute(vm, &host, nullptr, EVMC_LATEST_STABLE_REVISION, &msg, CODE, CODE_LEN);

    static const char hex[] = "0123456789abcdef";
    out("status ");
    out(static_cast<uint64_t>(r.status_code));
    out(" gas_used ");
    out(static_cast<uint64_t>(GAS - r.gas_left));
    out(" output ");
    for (size_t i = 0; i < r.output_size; ++i)
    {
        const char b[2] = {hex[r.output_data[i] >> 4], hex[r.output_data[i] & 15]};
        out(b, 2);
    }
    out("\n");
    halt(0);
}
