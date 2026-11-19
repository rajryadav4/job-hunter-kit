CXX ?= g++
CXXFLAGS ?= -std=c++17 -Wall -Wextra -O2

all: docdiff

docdiff: src/main.cpp src/diff.cpp src/diff.hpp src/lru_cache.hpp
	$(CXX) $(CXXFLAGS) -o $@ src/main.cpp src/diff.cpp

test_runner: tests/test_main.cpp src/diff.cpp src/diff.hpp src/lru_cache.hpp
	$(CXX) $(CXXFLAGS) -o $@ tests/test_main.cpp src/diff.cpp

test: test_runner
	./test_runner

clean:
	rm -f docdiff test_runner

.PHONY: all test clean
