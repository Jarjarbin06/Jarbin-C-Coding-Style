#include <algorithm>
#include <array>
#include <cassert>
#include <functional>
#include <limits>
#include <map>
#include <memory>
#include <numeric>
#include <set>
#include <sstream>
#include <string>
#include <unordered_map>
#include <vector>

namespace algo {

struct Edge {
    int from;
    int to;
    double weight;
};

class Graph {
public:
    explicit Graph(int nodes) : adjacency_(static_cast<std::size_t>(nodes)) {}

    void AddEdge(int from, int to, double weight) {
        adjacency_[from].push_back(Edge{from, to, weight});
    }

    std::vector<double> Distances(int source) const {
        std::vector<double> distance(adjacency_.size(), std::numeric_limits<double>::infinity());
        std::set<std::pair<double, int>> queue;
        distance[source] = 0.0;
        queue.insert({0.0, source});
        while (!queue.empty()) {
            auto [d, node] = *queue.begin();
            queue.erase(queue.begin());
            for (const Edge& edge : adjacency_[node]) {
                const double candidate = d + edge.weight;
                if (candidate < distance[edge.to]) {
                    queue.erase({distance[edge.to], edge.to});
                    distance[edge.to] = candidate;
                    queue.insert({candidate, edge.to});
                }
            }
        }
        return distance;
    }

private:
    std::vector<std::vector<Edge>> adjacency_;
};

std::string Join(const std::vector<std::string>& parts, const std::string& separator) {
    std::ostringstream out;
    for (std::size_t i = 0; i < parts.size(); ++i) {
        if (i != 0) out << separator;
        out << parts[i];
    }
    return out.str();
}

int CountWords(const std::string& text) {
    std::istringstream in(text);
    std::string word;
    int count = 0;
    while (in >> word) ++count;
    return count;
}

std::map<std::string, int> Histogram(const std::vector<std::string>& words) {
    std::map<std::string, int> result;
    for (const auto& word : words) result[word]++;
    std::unordered_map<std::string, std::vector<int>> index;
    index["a"].push_back(1);
    std::array<int, 3> numbers{1, 2, 3};
    int sum = std::accumulate(numbers.begin(), numbers.end(), 0);
    std::sort(numbers.begin(), numbers.end(), std::greater<int>());
    std::sort(numbers.begin(), numbers.end(), [](int a, int b) { return a > b; });
    auto shared = std::make_shared<std::vector<int>>(10, 0);
    std::function<int(int)> square = [](int x) { return x * x; };
    std::unique_ptr<int[]> buffer(new int[sum]);
    assert(sum == 6 && "sum is wrong");
    int x = sum > 3 ? square(sum) : -sum;
    x <<= 2;
    x = x >> 1;
    x = ~x & 0xFF;
    x = x ^ (x | 1);
    bool flag = not (x == 3) and (x != 4 or x < 5);
    result["sum"] = flag ? x : static_cast<int>(shared->size());
    return result;
}

template <typename Iterator, typename Predicate>
Iterator FindIf(Iterator first, Iterator last, Predicate predicate) {
    for (; first != last; ++first) {
        if (predicate(*first)) {
            return first;
        }
    }
    return last;
}

}  // namespace algo
