// Runs one EVM bytecode in evmone, once, on this machine's own processor,
// and prints the result as evmone_run.cpp does, then the time the run took:
//
//   evmone-time baseline|advanced CODE.hex CALLDATA-hex GAS
//   status S gas_used G output HEX
//   ns N
//
// native.py runs the kernels through this for its evmone rows.
// native-setup.sh builds it.  The time is that of execute() alone, by the
// monotonic clock: it includes evmone's analysis of the code, which it does
// on every call, and excludes reading the arguments and starting the process.
#include <evmc/evmc.hpp>
#include <evmc/hex.hpp>
#include <evmc/mocked_host.hpp>
#include <evmone/evmone.h>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <iterator>
#include <string>

int main(int argc, char** argv)
{
    if (argc != 5)
        return 2;
    std::ifstream f{argv[2]};
    std::string hex{std::istreambuf_iterator<char>{f}, std::istreambuf_iterator<char>{}};
    while (!hex.empty() && (hex.back() == '\n' || hex.back() == ' '))
        hex.pop_back();
    const auto code = evmc::from_hex(hex);
    const auto input = evmc::from_hex(argv[3]);
    if (!code || !input)
        return 3;
    const int64_t gas = std::strtoll(argv[4], nullptr, 10);

    evmc::VM vm{evmc_create_evmone()};
    if (std::string{argv[1]} == "advanced")
        vm.set_option("advanced", "");
    evmc::MockedHost host;
    evmc_message msg{};
    msg.kind = EVMC_CALL;
    msg.gas = gas;
    msg.input_data = input->data();
    msg.input_size = input->size();
    const auto t0 = std::chrono::steady_clock::now();
    const auto r = vm.execute(host, EVMC_LATEST_STABLE_REVISION, msg, code->data(), code->size());
    const auto t1 = std::chrono::steady_clock::now();
    std::printf("status %d gas_used %lld output %s\n", static_cast<int>(r.status_code),
        static_cast<long long>(gas - r.gas_left),
        evmc::hex({r.output_data, r.output_size}).c_str());
    std::printf("ns %lld\n", static_cast<long long>(
        std::chrono::duration_cast<std::chrono::nanoseconds>(t1 - t0).count()));
    return 0;
}
