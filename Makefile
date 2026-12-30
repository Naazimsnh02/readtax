CFLAGS ?= -O2 -Wall -Wextra -Werror -std=c11

all: build/readtax-guest

build/readtax-guest: guest/helper.c
build/arena: experiments/arena.c

build/readtax-guest build/arena:
	@mkdir -p build
	$(CC) $(CFLAGS) -static -s -o $@ $<

test: all build/arena
	python3 -m unittest discover -s tests -t .

clean:
	rm -rf build

.PHONY: all test clean
