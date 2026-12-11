// A test file full of macros, as googletest and Qt code look.
#include <gtest/gtest.h>
#include "widgets.h"

class WidgetTest : public ::testing::Test {
protected:
    void SetUp() override { widget_ = widgets::Widget::Create(1); }
    void TearDown() override { delete widget_; }
    widgets::Widget* widget_ = nullptr;
};

TEST(WidgetBasics, HasId) {
    widgets::Widget widget(3);
    EXPECT_EQ(widget.id(), 3u);
    ASSERT_TRUE(widgets::IsValid(widget));
}

TEST_F(WidgetTest, CreateWorks) {
    ASSERT_NE(widget_, nullptr);
    EXPECT_EQ(widget_->id(), 1u) << "unexpected id";
}

class Window : public QObject {
    Q_OBJECT
public:
    explicit Window(QObject* parent = nullptr);
signals:
    void closed();
public slots:
    void close();
};

int main(int argc, char** argv) {
    ::testing::InitGoogleTest(&argc, argv);
    return RUN_ALL_TESTS();
}
