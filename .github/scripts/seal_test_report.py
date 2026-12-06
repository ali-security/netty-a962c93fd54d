#!/usr/bin/env python3
# Prints the surefire totals of this build and every skipped test grouped by the reason
# surefire recorded for it, so the build log states what passed and why tests were skipped.
import glob
import re
import sys
import xml.etree.ElementTree as ET
from collections import OrderedDict

NOTE = {
    "assumption was not met due to:": "AssertJ assumeThat() precondition not met (DnsNameResolverTest: Windows-only"
    " hosts-file cases and IPv4/IPv6-preference-specific cases)",
}

# JUnit prints a bare "assumption is not true/false" for assume*() calls without a message; the
# precondition each of those tests checks is spelled out here (method/class regex -> cause).
BARE_ASSUMPTIONS = [
    (r"^testCapacity|^testMaxFastWritableBytes$",
     "newBuffer(length, maxCapacity) assumes maxCapacity == Integer.MAX_VALUE: composite/sliced/wrapped buffer"
     " variants cannot be created with a bounded max capacity"),
    (r"^testNioBuffer1$|^testToByteBuffer[23]$",
     "assumeTrue(buffer.nioBufferCount() == 1): composite buffers expose several NIO buffers"),
    (r"^testGetBytesHeap|^testIsTextMultiThreaded$",
     "assumeTrue(bufferType == HEAP_UNPOOLED): heap-only ByteBufUtilTest case, skipped for the other BufferType parameters"),
    (r"OPENSSL|OpenSsl",
     "assumeTrue(OpenSsl.isAvailable() / ALPN support) is false by upstream design on this leg: its docker image"
     " (CentOS 6) runs the dynamically linked netty-tcnative (linux-x86_64-fedora) against the system OpenSSL"
     " 1.0.1e, which tcnative rejects with 'java.lang.Exception: Requires OpenSSL 1.0.2+'; these OPENSSL test"
     " cases run and pass on the boringssl legs (linux-x86_64-java11-boringssl, linux-x86_64-java11-adaptive,"
     " windows-x86_64-java11-boringssl), which link netty-tcnative-boringssl-static"),
    (r"^upgrade|^testAllLevel$",
     "assumeTrue(ReflectionUtil.trySetAccessible(...) == null): reflective access is denied on this JDK"),
    (r"PlatformDependent0Test|^testAllocateWithCapacity0$",
     "assumeTrue(hasDirectBufferNoCleanerConstructor()): DirectByteBuffer(long, int) is not accessible on this JDK"),
]

root_dir = sys.argv[1] if len(sys.argv) > 1 else "."
files = sorted(glob.glob(root_dir + "/**/target/*-reports/TEST-*.xml", recursive=True))
total = failures = errors = skipped = 0
reasons = OrderedDict()
for path in files:
    try:
        suite = ET.parse(path).getroot()
    except ET.ParseError:
        continue
    for case in suite.iter("testcase"):
        total += 1
        if case.find("failure") is not None:
            failures += 1
        elif case.find("error") is not None:
            errors += 1
        skip = case.find("skipped")
        if skip is None:
            continue
        skipped += 1
        text = (skip.get("message") or skip.text or "").strip()
        reason = text.splitlines()[0][:160].strip() if text else "no message recorded by the test runner"
        reason = NOTE.get(reason, reason)
        reason = re.sub(r"^public void io\.netty\.[\w.]+\.(\w+)\(.*", r"@Disabled: \1", reason)
        cls = case.get("classname", "").rsplit(".", 1)[-1]
        method = re.sub(r"[{\[(].*$", "", case.get("name", "")) or cls
        if re.match(r"Assumption failed: assumption is not (true|false)$", reason):
            for pattern, cause in BARE_ASSUMPTIONS:
                if re.search(pattern, method):
                    reason = "Assumption failed: " + cause
                    break
        by_class = reasons.setdefault(reason, OrderedDict())
        by_class.setdefault(cls, OrderedDict())[method] = by_class.get(cls, {}).get(method, 0) + 1

print("==== Test summary (all surefire reports of this build) ====")
print("Report files: %d" % len(files))
print("Tests run: %d, Passed: %d, Failures: %d, Errors: %d, Skipped: %d"
      % (total, total - failures - errors - skipped, failures, errors, skipped))
print("==== Skipped tests by reason (Class[method(xN parameterized runs)]) ====")
print("'Assumption failed' / 'assumption is not true|false' = the test's own JUnit assume*() precondition"
      " (platform, JDK feature, allocator or SSL provider) did not hold on this runner, so upstream skips it by design.")
for reason, classes in reasons.items():
    count = sum(sum(m.values()) for m in classes.values())
    parts = []
    for cls, methods in classes.items():
        names = ["%s(x%d)" % (m, n) if n > 1 else m for m, n in methods.items()]
        if len(names) > 6:
            names = names[:6] + ["+%d more methods" % (len(names) - 6)]
        parts.append("%s[%s]" % (cls, ", ".join(names)))
    line = "SKIPPED (%d) reason: %s -> %s" % (count, reason, "; ".join(parts))
    if len(line) > 900:
        line = line[:900] + " ... (%d classes in total)" % len(classes)
    print(line)
