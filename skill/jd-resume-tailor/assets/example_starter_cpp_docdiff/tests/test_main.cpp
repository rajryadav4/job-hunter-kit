#include <cassert>
#include <iostream>

#include "../src/diff.hpp"
#include "../src/lru_cache.hpp"

static void test_identical() {
    auto a = split_lines("one\ntwo\nthree\n", false);
    auto d = diff_lines(a, a);
    auto s = summarize(d, a.size(), a.size());
    assert(s.equal == 3 && s.added == 0 && s.removed == 0 && s.similarity == 1.0);
}

static void test_change() {
    auto a = split_lines("Policy: 123\nName: Alex\nAmount: 500\n", false);
    auto b = split_lines("Policy: 123\nName: Alex Y\nAmount: 500\n", false);
    auto s = summarize(diff_lines(a, b), a.size(), b.size());
    assert(s.equal == 2 && s.added == 1 && s.removed == 1);
}

static void test_ignore_whitespace() {
    auto a = split_lines("Total   due:  $40 \n", true);
    auto b = split_lines("Total due: $40\n", true);
    assert(summarize(diff_lines(a, b), a.size(), b.size()).equal == 1);
}

static void test_empty() {
    std::vector<std::string> none;
    auto b = split_lines("x\n", false);
    auto s = summarize(diff_lines(none, b), 0, b.size());
    assert(s.added == 1 && s.similarity == 0.0);
}

static void test_lru() {
    LRUCache<int, std::string> c(2);
    c.put(1, "a");
    c.put(2, "b");
    assert(c.get(1).value() == "a");  // 1 is now most recent
    c.put(3, "c");                     // evicts 2
    assert(!c.get(2).has_value());
    assert(c.get(3).value() == "c" && c.size() == 2);
}

int main() {
    test_identical();
    test_change();
    test_ignore_whitespace();
    test_empty();
    test_lru();
    std::cout << "All tests passed\n";
    return 0;
}
