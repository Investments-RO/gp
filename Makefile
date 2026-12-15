CC = gcc
CFLAGS = -O3 -std=c17 -Wall -Wextra -Wpedantic -ffp-contract=off
SRC = study.c market.c trees.c graphs.c

gp-study: $(SRC) gp.h market.h
	$(CC) $(CFLAGS) $(SRC) -o $@ -lcrypto -lm
