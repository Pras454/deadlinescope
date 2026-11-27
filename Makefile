# DeadlineScope QNX 8.0 demo target
#
# QNX build (requires QNX SDP 8.0, qcc on PATH):
#   make qnx
# Produces qnx_demo built for QNX 8.0 x86_64 (QEMU target).
#
# Host smoke build (Linux, for development only):
#   make host

qnx:
	qcc -Vgcc_ntox86_64 -O2 -Wall -o qnx_demo qnx_demo.c -lpthread

host:
	gcc -O2 -Wall -o qnx_demo_host qnx_demo.c -lpthread

clean:
	rm -f qnx_demo qnx_demo_host
