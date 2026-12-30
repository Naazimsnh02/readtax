/* A program whose every page is known: the control the page accounting is checked with.
 *   arena serve MEGABYTES    fills memory, writes its addresses to /tmp/arena, obeys /tmp/arena.ask
 *   arena write|read FILE    has the server write or read one byte of each page FILE lists */
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#define NEED(what) do { if (!(what)) { perror(#what); exit(1); } } while (0)

int main(int count, char **words)
{
	NEED(count == 3);
	if (strcmp(words[1], "serve")) {
		FILE *ask = fopen("/tmp/arena.ask", "w"), *answer;
		char line[16];
		NEED(ask);
		fprintf(ask, "%c %s\n", words[1][0], words[2]);
		fclose(ask);
		NEED(answer = fopen("/tmp/arena.done", "r"));
		NEED(fgets(line, sizeof line, answer) && !strcmp(line, "done\n"));
		return 0;
	}
	size_t size = (size_t)atoi(words[2]) << 20;
	volatile unsigned char *arena = mmap(0, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
	NEED(arena != MAP_FAILED);
	for (size_t at = 0; at < size; at += 8)
		*(volatile uint64_t *)(arena + at) = at * 0x9e3779b97f4a7c15u + 1;
	NEED(!mkfifo("/tmp/arena.ask", 0600) && !mkfifo("/tmp/arena.done", 0600));
	FILE *out = fopen("/tmp/arena.new", "w");
	NEED(out);
	for (size_t at = 0; at < size; at += 4096)
		fprintf(out, "%lx\n", (unsigned long)(arena + at));
	fclose(out);
	NEED(!rename("/tmp/arena.new", "/tmp/arena"));
	for (;;) {
		char what, path[256];
		unsigned long page, sum = 0;
		FILE *ask = fopen("/tmp/arena.ask", "r"), *list, *done;
		NEED(ask);
		NEED(fscanf(ask, "%c %255s", &what, path) == 2);
		fclose(ask);
		NEED(list = fopen(path, "r"));
		while (fscanf(list, "%lu", &page) == 1) {
			NEED(page < size / 4096);
			if (what == 'w')
				arena[page * 4096 + 123] ^= 255;
			else
				sum += arena[page * 4096 + 123];
		}
		fclose(list);
		NEED(done = fopen("/tmp/arena.done", "w"));
		fprintf(done, "done\n");
		fclose(done);
	}
}
