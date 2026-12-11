// C++17, C++20 and C++23 features.
#include <concepts>
#include <compare>
#include <coroutine>
#include <optional>
#include <ranges>
#include <span>
#include <string_view>
#include <variant>

#if __has_include(<format>)
#include <format>
#endif

namespace modern {

template <typename T>
concept Numeric = std::integral<T> || std::floating_point<T>;

template <typename T>
concept Printable = requires(T value) {
    { value.print() } -> std::same_as<void>;
};

template <Numeric T>
constexpr T Square(T value) {
    return value * value;
}

template <typename T>
    requires Numeric<T> && (sizeof(T) >= 4)
T Cube(T value) {
    return value * value * value;
}

auto Half(std::integral auto value) { return value / 2; }

struct Version {
    int major = 0;
    int minor = 0;
    auto operator<=>(const Version&) const = default;
};

consteval int Answer() { return 42; }
constinit int global_counter = 0;

struct [[nodiscard]] Result {
    std::optional<int> value;
    std::variant<int, std::string_view> payload;
};

Result Compute(std::span<const int> numbers) {
    if (auto it = std::ranges::find(numbers, 3); it != numbers.end()) {
        return Result{*it, "found"};
    }
    if constexpr (sizeof(int) == 4) {
        global_counter += 1'000'000;
    }
    auto [first, second] = std::pair{1, 2.0};
    auto evens = numbers | std::views::filter([](int n) { return n % 2 == 0; });
    for (int n : evens) {
        global_counter += n;
    }
    for (auto i = 0; auto n : numbers) {
        i += n;
    }
    std::string_view view = "text"sv;
    auto raw = R"json({"key": "value", "list": [1, 2, 3]})json";
    auto bits = 0b1010'1010;
    auto hex = 0xDEAD'BEEFull;
    auto real = 0x1.8p3;
    char8_t letter = u8'a';
    (void)view;
    (void)raw;
    (void)bits;
    (void)hex;
    (void)real;
    (void)letter;
    (void)first;
    (void)second;
    return {std::nullopt, 0};
}

struct Generator {
    struct promise_type {
        int current = 0;
        Generator get_return_object() { return {}; }
        std::suspend_always initial_suspend() noexcept { return {}; }
        std::suspend_always final_suspend() noexcept { return {}; }
        std::suspend_always yield_value(int value) {
            current = value;
            return {};
        }
        void return_void() {}
        void unhandled_exception() {}
    };
};

Generator Count(int limit) {
    for (int i = 0; i < limit; ++i) {
        co_yield i;
    }
    co_return;
}

int Dispatch(int value) {
    if consteval {
        return 0;
    } else {
        return value;
    }
}

enum class Mode { kFast, kSafe };

int Pick(Mode mode) {
    using enum Mode;
    switch (mode) {
        case kFast: return 1;
        case kSafe: return 2;
    }
    return 0;
}

auto MakeAdder = [](auto x) {
    return [x]<typename T>(T y) constexpr { return x + y; };
};

struct Designated {
    int a;
    int b;
};

Designated d{.a = 1, .b = 2};

}  // namespace modern
