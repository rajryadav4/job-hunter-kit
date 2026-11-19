// Line-based document diff using the longest common subsequence (LCS).
#pragma once
#include <string>
#include <vector>

enum class Op { Equal, Added, Removed };

struct DiffLine {
    Op op;
    std::string text;
};

struct DiffSummary {
    std::size_t equal = 0, added = 0, removed = 0;
    double similarity = 1.0;  // shared lines / max(lines in a, lines in b)
};

std::vector<std::string> split_lines(const std::string& text, bool normalize_ws);
std::vector<DiffLine> diff_lines(const std::vector<std::string>& a, const std::vector<std::string>& b);
DiffSummary summarize(const std::vector<DiffLine>& diff, std::size_t a_size, std::size_t b_size);
