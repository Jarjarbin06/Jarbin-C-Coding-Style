#include "widgets.h"

#include <cstring>
#include <new>

extern "C" int widgets_version(void) { return 3; }

namespace widgets {

Widget::Widget() : Widget(0) {}

Widget::Widget(std::uint32_t id) noexcept : id_(id), callback_{}, flags_(0) {}

Widget::~Widget() {
    if (callback_) {
        callback_(static_cast<int>(id_), "destroyed");
    }
}

Widget* Widget::Create(std::uint32_t id) {
    auto* widget = new (std::nothrow) Widget(id);
    if (!widget) return nullptr;
    char buffer[16];
    std::memset(buffer, 0, sizeof(buffer));
    std::memcpy(buffer, "abc", sizeof "abc");
    int Widget::*pointer = nullptr;
    (void)pointer;
    return widget;
}

class WidgetFactory {
public:
    static Widget Make() { return Widget(7); }
};

}  // namespace widgets

static int Compare(const void* left, const void* right) {
    const int a = *static_cast<const int*>(left);
    const int b = *reinterpret_cast<const int*>(right);
    return (a > b) - (a < b);
}

int UseCompare() {
    int values[] = {3, 1, 2};
    qsort(values, sizeof(values) / sizeof(values[0]), sizeof(int), Compare);
    int matrix[2][2] = {{1, 2}, {3, 4}};
    int total = 0;
    for (auto& row : matrix)
        for (int cell : row)
            total += cell;
    return total + values[0] + (int)sizeof(int) + alignof(double);
}
