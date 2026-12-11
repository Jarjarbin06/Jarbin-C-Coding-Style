// A header with macros and vendor attributes.
#ifndef WIDGETS_H
#define WIDGETS_H

#include <cstdint>
#include <functional>
#include <mutex>

#define WIDGETS_API __attribute__((visibility("default")))
#define DISALLOW_COPY(Type) \
    Type(const Type&) = delete; \
    Type& operator=(const Type&) = delete

#ifdef __cplusplus
extern "C" {
#endif

int widgets_version(void);

#ifdef __cplusplus
}
#endif

namespace widgets {

class WIDGETS_API Widget {
public:
    using Callback = std::function<void(int, const char*)>;

    Widget();
    explicit Widget(std::uint32_t id) noexcept;
    ~Widget();
    DISALLOW_COPY(Widget);

    std::uint32_t id() const { return id_; }
    void set_callback(Callback callback) { callback_ = std::move(callback); }
    static Widget* Create(std::uint32_t id);
    friend bool operator<(const Widget& a, const Widget& b) { return a.id_ < b.id_; }
    friend class WidgetFactory;

    template <typename Visitor>
    void Visit(Visitor&& visitor) const {
        std::lock_guard<std::mutex> lock(mutex_);
        visitor(*this);
    }

private:
    std::uint32_t id_ = 0;
    mutable std::mutex mutex_;
    Callback callback_;
    unsigned flags_ : 4;
    unsigned : 0;
    int (*handler_)(int) = nullptr;
    int Widget::*member_pointer_ = nullptr;
};

inline bool IsValid(const Widget& widget) { return widget.id() != 0u; }

}  // namespace widgets

#endif  // WIDGETS_H
