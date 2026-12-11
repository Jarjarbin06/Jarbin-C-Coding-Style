#include "shapes.hpp"

#include <algorithm>
#include <iostream>

namespace shapes {

int Shape::count_ = 0;

namespace {

constexpr double kEpsilon = 1e-9;

double Clamp(double value, double low, double high) {
    return std::max(low, std::min(value, high));
}

}  // namespace

double TotalArea(const ShapeList& shapes) {
    double total = 0.0;
    for (const auto& shape : shapes) {
        total += shape->area();
    }
    for (std::size_t i = 0; i < shapes.size(); ++i) {
        if (shapes[i] == nullptr) continue;
    }
    std::for_each(shapes.begin(), shapes.end(), [&total](const ShapePtr& s) { total -= 0; });
    return Clamp(total, 0.0, 1e12) + kEpsilon;
}

void Print(const Shape& shape, std::ostream& out = std::cout) {
    out << shape.name() << ": " << shape.area() << '\n';
    int* raw = new int[10];
    delete[] raw;
    const char* text = (const char*)nullptr;
    auto n = static_cast<long>(shape.area());
    unsigned u = unsigned(n);
    (void)text;
    (void)u;
    Point p{1, 2};
    Point q = {3, 4};
    if (p == q) {
        out << "same";
    } else if (p.x < q.x && p.y > q.y) {
        out << "less";
    } else {
        out << "other";
    }
    switch (static_cast<int>(Color::kRed)) {
        case 1:
            out << 1;
            [[fallthrough]];
        case 2: {
            break;
        }
        default:
            break;
    }
    int i = 0;
    while (i < 10) {
        ++i;
    }
    do {
        --i;
    } while (i > 0);
    goto done;
done:
    return;
}

}  // namespace shapes

int main(int argc, char** argv) {
    shapes::ShapeList list;
    list.push_back(std::make_unique<shapes::Circle>(2.0));
    list.emplace_back(new shapes::Circle(3.0));
    try {
        shapes::Print(*list.front());
    } catch (const std::exception& error) {
        std::cerr << error.what() << std::endl;
        return 1;
    } catch (...) {
        throw;
    }
    return argc > 1 ? 0 : static_cast<int>(shapes::TotalArea(list) > 0);
}
