#include "diff.hpp"

#include <algorithm>
#include <sstream>

namespace {
std::string normalize(const std::string& s) {
    std::string out;
    bool in_space = false;
    for (char c : s) {
        if (c == ' ' || c == '\t' || c == '\r') {
            in_space = true;
        } else {
            if (in_space && !out.empty()) out += ' ';
            out += c;
            in_space = false;
        }
    }
    return out;  // trims leading/trailing whitespace, collapses inner runs
}
}  // namespace

std::vector<std::string> split_lines(const std::string& text, bool normalize_ws) {
    std::vector<std::string> lines;
    std::istringstream in(text);
    std::string line;
    while (std::getline(in, line)) lines.push_back(normalize_ws ? normalize(line) : line);
    return lines;
}

std::vector<DiffLine> diff_lines(const std::vector<std::string>& a, const std::vector<std::string>& b) {
    const std::size_t n = a.size(), m = b.size();
    // dp[i][j] = LCS length of a[i..] and b[j..]
    std::vector<std::vector<std::size_t>> dp(n + 1, std::vector<std::size_t>(m + 1, 0));
    for (std::size_t i = n; i-- > 0;)
        for (std::size_t j = m; j-- > 0;)
            dp[i][j] = (a[i] == b[j]) ? dp[i + 1][j + 1] + 1 : std::max(dp[i + 1][j], dp[i][j + 1]);

    std::vector<DiffLine> out;
    std::size_t i = 0, j = 0;
    while (i < n && j < m) {
        if (a[i] == b[j]) { out.push_back({Op::Equal, a[i]}); ++i; ++j; }
        else if (dp[i + 1][j] >= dp[i][j + 1]) out.push_back({Op::Removed, a[i++]});
        else out.push_back({Op::Added, b[j++]});
    }
    while (i < n) out.push_back({Op::Removed, a[i++]});
    while (j < m) out.push_back({Op::Added, b[j++]});
    return out;
}

DiffSummary summarize(const std::vector<DiffLine>& diff, std::size_t a_size, std::size_t b_size) {
    DiffSummary s;
    for (const auto& d : diff) {
        if (d.op == Op::Equal) ++s.equal;
        else if (d.op == Op::Added) ++s.added;
        else ++s.removed;
    }
    const std::size_t denom = std::max(a_size, b_size);
    s.similarity = denom == 0 ? 1.0 : static_cast<double>(s.equal) / denom;
    return s;
}
