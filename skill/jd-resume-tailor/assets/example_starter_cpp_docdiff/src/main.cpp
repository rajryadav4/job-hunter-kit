// docdiff: compare two text documents line by line.
// Usage: docdiff [--ignore-ws] [--summary] old.txt new.txt
#include <fstream>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <string>

#include "diff.hpp"
#include "lru_cache.hpp"

static LRUCache<std::string, std::string> file_cache(16);  // avoids re-reading the same file

static bool read_file(const std::string& path, std::string& out) {
    if (auto hit = file_cache.get(path)) { out = *hit; return true; }
    std::ifstream in(path, std::ios::binary);
    if (!in) return false;
    std::ostringstream ss;
    ss << in.rdbuf();
    out = ss.str();
    file_cache.put(path, out);
    return true;
}

int main(int argc, char* argv[]) {
    bool ignore_ws = false, summary_only = false;
    std::string files[2];
    int nfiles = 0;
    for (int k = 1; k < argc; ++k) {
        std::string arg = argv[k];
        if (arg == "--ignore-ws") ignore_ws = true;
        else if (arg == "--summary") summary_only = true;
        else if (nfiles < 2) files[nfiles++] = arg;
    }
    if (nfiles != 2) {
        std::cerr << "usage: docdiff [--ignore-ws] [--summary] old.txt new.txt\n";
        return 2;
    }
    std::string a_text, b_text;
    for (int k = 0; k < 2; ++k) {
        if (!read_file(files[k], k == 0 ? a_text : b_text)) {
            std::cerr << "error: cannot read " << files[k] << "\n";
            return 2;
        }
    }
    auto a = split_lines(a_text, ignore_ws);
    auto b = split_lines(b_text, ignore_ws);
    auto diff = diff_lines(a, b);
    auto s = summarize(diff, a.size(), b.size());

    if (!summary_only)
        for (const auto& d : diff)
            std::cout << (d.op == Op::Equal ? "  " : d.op == Op::Added ? "+ " : "- ") << d.text << "\n";
    std::cout << "---\nequal: " << s.equal << "  added: " << s.added << "  removed: " << s.removed
              << "  similarity: " << std::fixed << std::setprecision(1) << s.similarity * 100 << "%\n";
    return (s.added || s.removed) ? 1 : 0;  // like diff(1): 0 = identical, 1 = differences
}
