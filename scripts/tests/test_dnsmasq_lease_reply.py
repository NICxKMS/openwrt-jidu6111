"""Exercise new lease RPC failure paths with the actual pinned libubox."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which("cc"), "Native C compiler required")
class LeaseReplyTests(unittest.TestCase):
    def setUp(self):
        dnsmasq = os.environ.get("JIDU6111_DNSMASQ_SOURCE")
        libubox = os.environ.get("JIDU6111_LIBUBOX_SOURCE")
        if not dnsmasq:
            paths = sorted((ROOT / "openwrt/build_dir").glob("target-*/**/dnsmasq-*/src/ubus.c"))
            if len(paths) > 1:
                self.fail("Multiple prepared dnsmasq sources; set JIDU6111_DNSMASQ_SOURCE explicitly")
            dnsmasq = paths[0].parents[1] if paths else None
        if not libubox:
            paths = sorted((ROOT / "openwrt/build_dir").glob("target-*/**/libubox-*/blobmsg.c"))
            if len(paths) > 1:
                self.fail("Multiple prepared libubox sources; set JIDU6111_LIBUBOX_SOURCE explicitly")
            libubox = paths[0].parent if paths else None
        if not dnsmasq or not libubox:
            self.skipTest("Prepared dnsmasq and libubox sources required")
        self.libubox = Path(libubox)
        self.code = (Path(dnsmasq) / "src/ubus.c").read_text()
        self.util = (Path(dnsmasq) / "src/util.c").read_text()

    def test_failed_nest_and_recovery(self):
        code = self.code
        start = code.index("static int ubus_handle_get_leases(", code.index("static int ubus_parse_lease_hex("))
        end = code.index("\n}\n", start) + 3
        program = r"""
#include <assert.h>
#include <arpa/inet.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include "blobmsg.h"
#define DHCP_CHADDR_MAX 16
#define UBUS_STATUS_OK 0
#define UBUS_STATUS_UNKNOWN_ERROR 9
#define CHECK(stmt) do { if (stmt) return UBUS_STATUS_UNKNOWN_ERROR; } while (0)
struct ubus_context { int unused; };
struct ubus_object { int unused; };
struct ubus_request_data { int unused; };
struct dhcp_lease {
  struct dhcp_lease *next;
  struct in_addr addr;
  int hwaddr_len, clid_len;
  unsigned char hwaddr[DHCP_CHADDR_MAX], *clid;
  char *hostname;
  time_t expires;
};
static struct blob_buf b;
static struct dhcp_lease lease;
static struct dhcp_lease *leases;
static int replies;
static time_t dnsmasq_time(void) { return 100; }
static struct dhcp_lease *lease_get_all(void) { return leases; }
static int ubus_send_reply(struct ubus_context *ctx, struct ubus_request_data *req,
                           struct blob_attr *msg) {
  (void)ctx; (void)req;
  assert(msg == b.buf && b.head == msg);
  struct blob_attr *array, *entry, *field;
  int outer_rem, array_rem, table_rem;
  int arrays = 0, tables = 0, addresses = 0;
  blob_for_each_attr(array, msg, outer_rem) {
    assert(blobmsg_check_attr(array, true));
    assert(blobmsg_type(array) == BLOBMSG_TYPE_ARRAY);
    assert(strcmp(blobmsg_name(array), "leases") == 0);
    arrays++;
    blobmsg_for_each_attr(entry, array, array_rem) {
      assert(blobmsg_check_attr(entry, false));
      assert(blobmsg_type(entry) == BLOBMSG_TYPE_TABLE);
      tables++;
      blobmsg_for_each_attr(field, entry, table_rem) {
        assert(blobmsg_check_attr(field, true));
        if (strcmp(blobmsg_name(field), "ip") == 0) {
          assert(blobmsg_type(field) == BLOBMSG_TYPE_STRING);
          assert(strcmp(blobmsg_get_string(field), "192.0.2.1") == 0);
          addresses++;
        }
      }
      assert(table_rem == 0);
    }
    assert(array_rem == 0);
  }
  assert(outer_rem == 0);
  assert(arrays == 1 && tables == 1 && addresses == 1);
  replies++;
  return 0;
}
static bool refuse_growth(struct blob_buf *buf, int n) {
  (void)buf; (void)n;
  return false;
}
static void buffer(int capacity) {
  blob_buf_free(&b);
  b.buf = calloc(1, capacity);
  assert(b.buf);
  b.buflen = capacity;
  b.grow = refuse_growth;
}
""" + code[start:end] + r"""
int main(void) {
  /* Init succeeds but there is no room for the reply array. */
  buffer(sizeof(struct blob_attr));
  leases = NULL;
  assert(ubus_handle_get_leases(NULL, NULL, NULL, NULL, NULL) == UBUS_STATUS_UNKNOWN_ERROR);
  assert(replies == 0);

  /* Measure the exact used bytes after opening an array, then leave
     no room for its first table. This is real libubox, not a mocked cookie. */
  buffer(512);
  assert(blob_buf_init(&b, 0) == 0);
  assert(blobmsg_open_array(&b, "leases"));
  int used = (char *)b.head - (char *)b.buf + blob_pad_len(b.head);
  buffer(used);
  leases = &lease;
  lease.expires = 200;
  assert(inet_pton(AF_INET, "192.0.2.1", &lease.addr) == 1);
  assert(ubus_handle_get_leases(NULL, NULL, NULL, NULL, NULL) == UBUS_STATUS_UNKNOWN_ERROR);
  assert(replies == 0);

  /* A subsequent normal request must recover the same buffer even
     after the table allocation failed and left an open array. */
  b.grow = NULL;
  assert(ubus_handle_get_leases(NULL, NULL, NULL, NULL, NULL) == UBUS_STATUS_OK);
  assert(replies == 1);
  blob_buf_free(&b);
  return 0;
}
"""
        self.run_fixture(program)

    def test_malformed_requests_rejected_before_mutation(self):
        code = self.code
        policy_start = code.index("enum {\n  ADD_LEASE_IP,")
        policy_end = code.index("static int ubus_handle_add_lease(", policy_start)
        policies = code[policy_start:policy_end]
        parse = self.util[self.util.index("int parse_hex("):self.util.index("\n/* return 0 for no match")]
        identity_start = code.index("static int ubus_parse_lease_hex(")
        identity_end = code.index("\n}\n", identity_start) + 3
        policies += parse + code[identity_start:identity_end]
        for signature in ("static int check_name(", "int legal_hostname("):
            start = self.util.index(signature)
            end = self.util.index("\n}", start) + 2
            policies += "\n" + self.util[start:end]
        helper_start = code.find("static int ubus_lease_request_complete(")
        if helper_start >= 0:
            helper_end = code.index("\n}\n", helper_start) + 3
            policies += code[helper_start:helper_end]
        # Compile the exact handler entry paths through their required-field
        # checks and add-lease identity validation, replacing only the
        # subsequent mutation path with a sentinel.
        def prefix(operation, stop):
            start = code.index(f"static int ubus_handle_{operation}_lease(",
                               code.index("static int ubus_parse_lease_hex("))
            end = code.index(stop, start)
            return code[start:end] + "  return UBUS_STATUS_OK;\n}\n"

        program = r"""
#include <assert.h>
#include <arpa/inet.h>
#include <time.h>
#include <ctype.h>
#include <stdio.h>
#include "blobmsg.h"
#define DHCP_CHADDR_MAX 16
#define MAXDNAME 255
#define MAXLABEL 63
#define ARPHRD_ETHER 1
#define UBUS_STATUS_OK 0
#define UBUS_STATUS_INVALID_ARGUMENT 2
#define LOG_ERR 3
#define _(s) (s)
#define my_syslog(...) ((void)0)
struct ubus_context { int unused; };
struct ubus_object { int unused; };
struct ubus_request_data { int unused; };
struct dhcp_lease { int unused; };
union all_addr { struct in_addr addr4; struct in6_addr addr6; };
static time_t dnsmasq_time(void) { return 100; }
""" + policies + prefix("add", "  for (i = 0; i < hw_len; i++)") + prefix(
            "delete", "  ipaddr = blobmsg_get_string") + r"""
static void corrupt_last_string(struct blob_buf *b) {
  struct blob_attr *attr, *last = NULL;
  int rem;
  blob_for_each_attr(attr, b->head, rem)
    last = attr;
  assert(last && blobmsg_data_len(last));
  char *data = blobmsg_data(last);
  data[blobmsg_data_len(last) - 1] = 'X';
}
static void truncate_last_attribute(struct blob_buf *b) {
  struct blob_attr *attr, *last = NULL;
  int rem;
  blob_for_each_attr(attr, b->head, rem)
    last = attr;
  assert(last);
  blob_set_raw_len(last, blob_raw_len(last) + 64);
}
int main(void) {
  struct blob_buf b = {};
  assert(!blob_buf_init(&b, 0));
  assert(!blobmsg_add_string(&b, "ip", "192.0.2.1"));
  assert(!blobmsg_add_string(&b, "mac", "02:00:00:00:00:01"));
  assert(!blobmsg_add_u32(&b, "expires", 60));
  assert(!blobmsg_add_string(&b, "hostname", "fixture"));
  assert(ubus_handle_add_lease(NULL, NULL, NULL, NULL, b.head) == UBUS_STATUS_OK);
  corrupt_last_string(&b);
  assert(ubus_handle_add_lease(NULL, NULL, NULL, NULL, b.head) == UBUS_STATUS_INVALID_ARGUMENT);
  truncate_last_attribute(&b);
  assert(ubus_handle_add_lease(NULL, NULL, NULL, NULL, b.head) == UBUS_STATUS_INVALID_ARGUMENT);
  assert(!blob_buf_init(&b, 0));
  assert(!blobmsg_add_string(&b, "ip", "192.0.2.1"));
  assert(!blobmsg_add_string(&b, "mac", "02:00:00:00:00:01"));
  assert(!blobmsg_add_u32(&b, "expires", 60));
  unsigned int original = blob_raw_len(b.head);
  for (unsigned int n = 1; n < sizeof(struct blob_attr); n++) {
    blob_set_raw_len(b.head, original + n);
    assert(ubus_handle_add_lease(NULL, NULL, NULL, NULL, b.head) == UBUS_STATUS_INVALID_ARGUMENT);
  }
  assert(ubus_handle_add_lease(NULL, NULL, NULL, NULL, NULL) == UBUS_STATUS_INVALID_ARGUMENT);

  /* A 256-byte ID exceeds read_leases()'s 764-character token limit.
     The 255-byte boundary must remain accepted, but the next byte
     must be rejected before allocation or mutation. */
  char id[3 * 256 + 1];
  for (int n = 255; n <= 256; n++) {
    for (int i = 0; i < n; i++)
      sprintf(id + 3*i, "%02x:", i & 255);
    id[3*n - 1] = 0;
    assert(!blob_buf_init(&b, 0));
    assert(!blobmsg_add_string(&b, "ip", "192.0.2.1"));
    assert(!blobmsg_add_string(&b, "mac", "02:00:00:00:00:01"));
    assert(!blobmsg_add_u32(&b, "expires", 60));
    assert(!blobmsg_add_string(&b, "client_id", id));
    assert(ubus_handle_add_lease(NULL, NULL, NULL, NULL, b.head) ==
           (n == 255 ? UBUS_STATUS_OK : UBUS_STATUS_INVALID_ARGUMENT));
  }


  /* The legacy validator checks only the first hostname label for
     permitted characters. The RPC must not persist whitespace or
     an empty normalized name in the whitespace-delimited lease file. */
  const char *names[] = {"valid-host", "a.valid.domain", "valid.",
                         "a.bad name", ".", "a.bad\tname", ""};
  for (unsigned int i = 0; i < sizeof(names)/sizeof(names[0]); i++) {
    assert(!blob_buf_init(&b, 0));
    assert(!blobmsg_add_string(&b, "ip", "192.0.2.1"));
    assert(!blobmsg_add_string(&b, "mac", "02:00:00:00:00:01"));
    assert(!blobmsg_add_u32(&b, "expires", 60));
    assert(!blobmsg_add_string(&b, "hostname", names[i]));
    assert(ubus_handle_add_lease(NULL, NULL, NULL, NULL, b.head) ==
           (i < 3 || i == 6 ? UBUS_STATUS_OK : UBUS_STATUS_INVALID_ARGUMENT));
  }

  assert(!blob_buf_init(&b, 0));
  assert(!blobmsg_add_string(&b, "ip", "192.0.2.1"));
  assert(!blobmsg_add_string(&b, "extra", "fixture"));
  assert(ubus_handle_delete_lease(NULL, NULL, NULL, NULL, b.head) == UBUS_STATUS_OK);
  corrupt_last_string(&b);
  assert(ubus_handle_delete_lease(NULL, NULL, NULL, NULL, b.head) == UBUS_STATUS_INVALID_ARGUMENT);
  truncate_last_attribute(&b);
  assert(ubus_handle_delete_lease(NULL, NULL, NULL, NULL, b.head) == UBUS_STATUS_INVALID_ARGUMENT);
  assert(ubus_handle_delete_lease(NULL, NULL, NULL, NULL, NULL) == UBUS_STATUS_INVALID_ARGUMENT);
  blob_buf_free(&b);
  return 0;
}
"""
        self.run_fixture(program)

    def run_fixture(self, program):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "test.c"
            binary = Path(directory) / "test"
            source.write_text(program)
            subprocess.run(["cc", "-std=gnu11", "-O2", "-iquote", str(self.libubox),
                            str(source), str(self.libubox / "blob.c"), str(self.libubox / "blobmsg.c"),
                            "-o", str(binary)], check=True)
            subprocess.run([str(binary)], cwd=directory, check=True)


if __name__ == "__main__":
    unittest.main()
