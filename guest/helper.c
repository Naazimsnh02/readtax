/* Read Tax's half inside the machine: one static program, x86-64 Linux, run as root.
 *
 *   readtax-guest who             frames on stdin -> what uses each of them now
 *   readtax-guest frames PID      addresses of PID on stdin -> the frame behind each
 *   readtax-guest hold SECONDS COMMAND...
 *                                 waits, says "start", runs COMMAND, says "end STATUS NANOSECONDS"
 *
 * A frame is a guest page number, as /proc/PID/pagemap tells it. Frames come and go as
 * "FIRST COUNT" runs, one to a line, so that neither side needs a JSON library.
 */
#define _GNU_SOURCE
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

enum { PAGE = 4096, CHUNK = 65536 };
#define PRESENT (1ULL << 63)
#define FRAME ((1ULL << 55) - 1)

/* Documentation/admin-guide/mm/pagemap.rst */
enum { LRU = 5, SLAB = 7, BUDDY = 10, ANON = 12, SWAPBACKED = 14, UNEVICTABLE = 18, PGTABLE = 26 };

static void die(const char *what)
{
	fprintf(stderr, "readtax-guest: %s: %s\n", what, errno ? strerror(errno) : "failed");
	exit(1);
}

static void *more(void *old, size_t size)
{
	void *new = realloc(old, size);
	if (!new)
		die("memory");
	return new;
}

struct owner {
	char *name;
	uint64_t pages;
};
static struct owner *owners;
static uint32_t owner_count;

static uint32_t owner(const char *name)
{
	for (uint32_t at = owner_count; at--;)
		if (!strcmp(owners[at].name, name))
			return at;
	owners = more(owners, (owner_count + 1) * sizeof *owners);
	owners[owner_count] = (struct owner){ .name = strdup(name) };
	return owner_count++;
}

/* What each frame asked about belongs to: 0 not asked, 1 asked and unknown, else owner + 2. */
static uint32_t *belongs;
static uint64_t frames_known;

static void read_asked(void)
{
	uint64_t first, count;
	while (scanf("%" SCNu64 " %" SCNu64, &first, &count) == 2) {
		uint64_t end = first + count;
		if (end < first || end > 1ULL << 32) {
			errno = ERANGE;
			die("frames");
		}
		if (end > frames_known) {
			belongs = more(belongs, end * sizeof *belongs);
			memset(belongs + frames_known, 0, (end - frames_known) * sizeof *belongs);
			frames_known = end;
		}
		for (uint64_t frame = first; frame < end; frame++)
			belongs[frame] = 1;
	}
}

static void of_process(int pid)
{
	static uint64_t entries[CHUNK];
	char path[64], comm[64] = "?", line[4600], name[4800];
	snprintf(path, sizeof path, "/proc/%d/comm", pid);
	FILE *file = fopen(path, "re");
	if (file) {
		if (fgets(comm, sizeof comm, file))
			comm[strcspn(comm, "\n")] = 0;
		fclose(file);
	}
	snprintf(path, sizeof path, "/proc/%d/maps", pid);
	FILE *maps = fopen(path, "re");
	snprintf(path, sizeof path, "/proc/%d/pagemap", pid);
	int pagemap = open(path, O_RDONLY | O_CLOEXEC);
	if (!maps || pagemap < 0)
		goto out; /* It ended meanwhile, or it is a kernel thread. */
	while (fgets(line, sizeof line, maps)) {
		uint64_t start, end;
		char mode[5];
		int at = 0;
		if (sscanf(line, "%" SCNx64 "-%" SCNx64 " %4s %*s %*s %*s %n", &start, &end, mode, &at) < 3)
			continue;
		if (!strncmp(mode, "---", 3) || start >> 47)
			continue;
		char *what = line + at;
		what[strcspn(what, "\n")] = 0;
		snprintf(name, sizeof name, "process\t%d\t%s\t%s", pid, comm, *what ? what : "[anonymous]");
		uint32_t mine = UINT32_MAX;
		for (uint64_t page = start / PAGE; page < end / PAGE;) {
			uint64_t want = end / PAGE - page;
			if (want > CHUNK)
				want = CHUNK;
			ssize_t got = pread(pagemap, entries, want * 8, (off_t)(page * 8));
			if (got <= 0)
				break;
			for (uint64_t each = 0; each < (uint64_t)got / 8; each++) {
				uint64_t frame = entries[each] & FRAME;
				if (!(entries[each] & PRESENT) || frame >= frames_known || belongs[frame] != 1)
					continue;
				if (mine == UINT32_MAX)
					mine = owner(name);
				belongs[frame] = mine + 2;
			}
			page += (uint64_t)got / 8;
		}
	}
out:
	if (maps)
		fclose(maps);
	if (pagemap >= 0)
		close(pagemap);
}

static const char *of_kernel(uint64_t flags)
{
#define HAS(bit) (flags >> (bit) & 1)
	if (HAS(BUDDY))
		return "kernel\t-\t-\tfree";
	if (HAS(PGTABLE))
		return "kernel\t-\t-\tpage tables";
	if (HAS(SLAB))
		return "kernel\t-\t-\tslab";
	if (HAS(ANON))
		return "kernel\t-\t-\tprogram memory, no process found";
	if (HAS(LRU) || HAS(UNEVICTABLE))
		return HAS(SWAPBACKED) ? "kernel\t-\t-\ttmpfs and shared memory" : "kernel\t-\t-\tfile cache";
	return "kernel\t-\t-\tother";
#undef HAS
}

static void who(void)
{
	/* This program would otherwise count itself among the machine's processes. */
	int self = getpid();
	read_asked();
	DIR *proc = opendir("/proc");
	if (!proc)
		die("/proc");
	for (struct dirent *entry; (entry = readdir(proc));)
		if (isdigit((unsigned char)entry->d_name[0]) && atoi(entry->d_name) != self)
			of_process(atoi(entry->d_name));
	closedir(proc);
	int kinds = open("/proc/kpageflags", O_RDONLY | O_CLOEXEC);
	if (kinds < 0)
		die("/proc/kpageflags");
	for (uint64_t frame = 0; frame < frames_known; frame++) {
		uint64_t flags;
		if (!belongs[frame])
			continue;
		if (belongs[frame] == 1) {
			const char *kind = "kernel\t-\t-\tno such page in the guest";
			if (pread(kinds, &flags, 8, (off_t)(frame * 8)) == 8 && !(flags >> 20 & 1))
				kind = of_kernel(flags);
			belongs[frame] = owner(kind) + 2;
		}
		owners[belongs[frame] - 2].pages++;
	}
	for (uint32_t at = 0; at < owner_count; at++)
		printf("%" PRIu64 "\t%s\n", owners[at].pages, owners[at].name);
}

static void frames(int pid)
{
	char path[64];
	uint64_t address, entry;
	snprintf(path, sizeof path, "/proc/%d/pagemap", pid);
	int pagemap = open(path, O_RDONLY | O_CLOEXEC);
	if (pagemap < 0)
		die(path);
	while (scanf("%" SCNx64, &address) == 1) {
		errno = 0;
		if (pread(pagemap, &entry, 8, (off_t)(address / PAGE * 8)) != 8)
			die("pagemap");
		if (!(entry & PRESENT)) {
			puts("-");
			continue;
		}
		if (!(entry & FRAME)) {
			errno = EPERM;
			die("page numbers are hidden: this needs CAP_SYS_ADMIN");
		}
		printf("%" PRIu64 "\n", (uint64_t)(entry & FRAME));
	}
}

static int hold(unsigned seconds, char **command)
{
	struct timespec from, to;
	int status;
	sleep(seconds);
	puts("start");
	fflush(stdout);
	clock_gettime(CLOCK_MONOTONIC, &from);
	pid_t child = vfork();
	if (child < 0)
		die("fork");
	if (!child) {
		/* The command's output would be guest memory written on the measure's account. */
		int null = open("/dev/null", O_RDWR);
		dup2(null, 0);
		dup2(null, 1);
		execvp(command[0], command);
		_exit(127);
	}
	while (waitpid(child, &status, 0) < 0)
		if (errno != EINTR)
			die("wait");
	clock_gettime(CLOCK_MONOTONIC, &to);
	printf("end %d %" PRId64 "\n", WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status),
	       (int64_t)(to.tv_sec - from.tv_sec) * 1000000000 + to.tv_nsec - from.tv_nsec);
	return 0;
}

int main(int count, char **words)
{
	if (count == 2 && !strcmp(words[1], "who"))
		return who(), 0;
	if (count == 3 && !strcmp(words[1], "frames"))
		return frames(atoi(words[2])), 0;
	if (count > 3 && !strcmp(words[1], "hold"))
		return hold((unsigned)atoi(words[2]), words + 3);
	fputs("usage: readtax-guest who | frames PID | hold SECONDS COMMAND...\n", stderr);
	return 2;
}
