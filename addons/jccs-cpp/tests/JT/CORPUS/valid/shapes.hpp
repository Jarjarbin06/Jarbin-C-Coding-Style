// Shapes: a small class hierarchy (C++11).
#ifndef SHAPES_SHAPES_HPP_
#define SHAPES_SHAPES_HPP_

#include <cmath>
#include <memory>
#include <string>
#include <vector>

namespace shapes {

/// Base class of every shape.
class Shape {
public:
    Shape() = default;
    Shape(const Shape&) = delete;
    Shape& operator=(const Shape&) = delete;
    Shape(Shape&&) noexcept = default;
    Shape& operator=(Shape&&) noexcept = default;
    virtual ~Shape() = default;

    virtual double area() const = 0;
    virtual std::string name() const { return "shape"; }
    explicit operator bool() const noexcept { return area() > 0.0; }

protected:
    static int count_;
};

class Circle final : public Shape {
public:
    explicit Circle(double radius) : radius_{radius} {}
    double area() const override { return M_PI * radius_ * radius_; }
    std::string name() const override { return "circle"; }

private:
    double radius_ = 1.0;
};

struct Point {
    int x{0};
    int y{0};
    bool operator==(const Point& other) const { return x == other.x && y == other.y; }
};

using ShapePtr = std::unique_ptr<Shape>;
typedef std::vector<ShapePtr> ShapeList;
typedef void (*Visitor)(const Shape&);

enum class Color : unsigned char { kRed = 1, kGreen, kBlue };
enum Legacy { LEGACY_A, LEGACY_B = 4 };

}  // namespace shapes

#endif  // SHAPES_SHAPES_HPP_
