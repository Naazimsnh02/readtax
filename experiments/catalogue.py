"""A small service that keeps its data in Python objects, as many do. Runs inside the machine.

  GET /objects/PASSES    adds up a price from each of ROWS objects
  GET /array/PASSES      the same numbers from an array of plain doubles
Answers how long each pass took, in nanoseconds.
"""
import array
import gc
import http.server
import os
import sys
import time

ROWS = 500_000


class Row:
    __slots__ = ("id", "price")

    def __init__(self, id, price):
        self.id, self.price = id, price


rows = [Row(number, number * 0.01) for number in range(ROWS)]
prices = array.array("d", (row.price for row in rows))
port = int(sys.argv[1])
if sys.argv[2] == "freeze":
    gc.collect()
    gc.freeze()
with open(f"/tmp/pid-{port}", "w") as out:
    out.write(str(os.getpid()))
with open(f"/tmp/addresses-{port}", "w") as out:
    out.writelines(f"{id(row):x}\n{id(row.price):x}\n" for row in rows)


class Answer(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        _, kind, passes = self.path.split("/")
        took = []
        for _ in range(int(passes)):
            start = time.perf_counter_ns()
            total = sum(row.price for row in rows) if kind == "objects" else sum(prices)
            took.append(time.perf_counter_ns() - start)
        body = f"{total:.2f} {' '.join(map(str, took))}\n".encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


http.server.HTTPServer(("127.0.0.1", port), Answer).serve_forever()
