#pragma once

#include <cstddef>
#include <map>
#include <tuple>
#include <type_traits>
#include <utility>
#include <vector>

namespace util::detail {

template <typename T, std::size_t N = 4>
class SmallVector {
public:
    using value_type = T;
    using iterator = T*;
    template <typename... Args>
    T& emplace_back(Args&&... args) {
        return *new (&data_[size_++]) T(std::forward<Args>(args)...);
    }
    iterator begin() { return data_; }
    iterator end() { return data_ + size_; }
    std::size_t size() const { return size_; }

private:
    T data_[N];
    std::size_t size_ = 0;
};

template <typename T>
struct is_small : std::false_type {};

template <typename T, std::size_t N>
struct is_small<SmallVector<T, N>> : std::true_type {};

template <typename T>
inline constexpr bool is_small_v = is_small<T>::value;

template <typename Key, typename Value, typename Compare = std::less<Key>>
using Dictionary = std::map<Key, std::vector<Value>, Compare>;

template <class T>
typename std::enable_if<std::is_integral<T>::value, T>::type Twice(T value) {
    return value * 2;
}

template <typename... Ts>
auto Sum(Ts... values) -> decltype((values + ...)) {
    return (values + ...);
}

template <typename F, typename... Args>
decltype(auto) Invoke(F&& f, Args&&... args) {
    return std::forward<F>(f)(std::forward<Args>(args)...);
}

template <template <typename> class Container, typename T>
Container<T> Wrap(const T& value) {
    return Container<T>{value};
}

template <>
inline int Twice<int>(int value) {
    return value << 1;
}

extern template class SmallVector<int>;

}  // namespace util::detail
