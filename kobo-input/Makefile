# Cross-compile kobo-input for Kobo (ARM hard-float) with NickelTC:
#   docker run --rm -v "$PWD:/w" -w /w ghcr.io/pgaskin/nickeltc:1 make -C kobo-input
CROSS ?= arm-nickel-linux-gnueabihf-
CFLAGS ?= -O2 -std=gnu99 -Wall -Wextra -Werror

kobo-input: kobo-input.c
	$(CROSS)gcc $(CFLAGS) -o $@ $<
	$(CROSS)strip $@

clean:
	rm -f kobo-input
.PHONY: clean
