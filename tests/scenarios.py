"""The six demo cases of the project document as two complete games.

TWO_PLAYER: one game in two-player mode (also the sample run of the report).
AUTO: one game against the machine with all machine switches off; the human
plays A.

A TWO_PLAYER step is (case, side, move, kind, score_a, score_b, note):
    move   "seq ack rwnd len", "ERROR", or "WAIT" (time limit runs out)
    kind   valid, impossible, reply (answer to an unresolved impossible
           packet), error or timeout
    score  the score after the step
"""

TWO_PLAYER = [
    # case 1: normal data exchange
    (1, "A", "0 0 100 10", "valid", 0, 0, "A sends bytes 0-9"),
    (1, "B", "0 10 100 20", "valid", 0, 0, "B acks 10, sends bytes 0-19"),
    (1, "A", "10 20 100 10", "valid", 0, 0, "A sends bytes 10-19"),
    # case 2: three duplicate ACKs (example of the project document)
    (2, "B", "20 10 100 5", "valid", 0, 0, "B pretends packet 3 was lost: dup 1"),
    (2, "A", "20 25 100 10", "valid", 0, 0, "A continues with new data"),
    (2, "B", "25 10 100 5", "valid", 0, 0, "dup 2"),
    (2, "A", "30 30 100 10", "valid", 0, 0, "A continues with new data"),
    (2, "B", "30 10 100 5", "valid", 0, 0, "dup 3"),
    # case 3: Go-Back-N
    (3, "A", "10 35 100 10", "valid", 0, 0, "A retransmits bytes 10-19"),
    (3, "B", "35 20 100 5", "valid", 0, 0, "ack 20"),
    (3, "A", "20 40 100 10", "valid", 0, 0, "bytes 20-29 again"),
    (3, "B", "40 30 100 5", "valid", 0, 0, "ack 30"),
    (3, "A", "30 45 100 10", "valid", 0, 0, "bytes 30-39 again"),
    (3, "B", "45 40 100 5", "valid", 0, 0, "ack 40, loss repaired"),
    # case 4: flow control
    (4, "A", "40 50 100 70", "valid", 0, 0, "A sends bytes 40-109"),
    (4, "B", "50 110 30 5", "valid", 0, 0, "small window: rwnd 30"),
    (4, "A", "110 55 100 30", "valid", 0, 0, "A sends exactly 30 bytes"),
    (4, "B", "55 140 0 5", "valid", 0, 0, "B closes the window"),
    (4, "A", "140 60 100 10", "impossible", 0, 0, "data into closed window"),
    (4, "B", "ERROR", "error", 0, 1, "B catches it"),
    (4, "B", "WAIT", "timeout", 0, 0, "B does not reopen the window in time"),
    (4, "B", "60 140 50 5", "valid", 0, 0, "window update: rwnd 50"),
    (4, "A", "140 65 100 10", "valid", 0, 0, "A continues"),
    # case 5: declaring ERROR
    (5, "B", "65 150 20 5", "impossible", 0, 0, "rwnd shrinks too much"),
    (5, "A", "ERROR", "error", 1, 0, "scenario 1: A catches it"),
    (5, "B", "65 150 50 5", "valid", 1, 0, "B sends again"),
    (5, "A", "ERROR", "error", 0, 0, "wrong ERROR"),
    (5, "A", "150 70 100 10", "valid", 0, 0, "A sends a proper packet"),
    # case 6: missed error
    (6, "B", "80 160 100 5", "impossible", 0, 0, "seq should be 70"),
    (6, "A", "160 85 100 10", "reply", 0, 0, "A does not notice"),
    (6, "B", "ERROR", "error", 0, 1, "scenario 2: B reports it"),
    (6, "B", "70 160 100 5", "valid", 0, 1, "B sends again"),
    (6, "A", "160 80 100 10", "impossible", 0, 1, "ack for unsent data"),
    (6, "B", "75 170 100 5", "reply", 0, 1, "B does not notice"),
    (6, "A", "170 80 100 10", "reply", -1, 0, "scenario 3: nobody noticed"),
    (6, "A", "160 75 100 10", "valid", -1, 0, "A sends again"),
    (6, "B", "75 170 100 5", "valid", -1, 0, "game goes on"),
]

# (case, human move, expected machine answer, score_a, score_b, note)
# machine answer: "seq ack rwnd len", "ERROR", or "-" when it stays silent
AUTO = [
    # case 1
    (1, "0 0 100 10", "0 10 100 10", 0, 0, "normal exchange"),
    (1, "10 10 100 10", "10 20 100 10", 0, 0, "normal exchange"),
    # case 2: the human pretends the machine's bytes 10-19 were lost
    (2, "20 10 100 10", "20 30 100 10", 0, 0, "dup 1"),
    (2, "30 10 100 10", "30 40 100 10", 0, 0, "dup 2"),
    (2, "40 10 100 10", "10 50 100 10", 0, 0, "dup 3: machine goes back"),
    # case 3
    (3, "50 20 100 10", "20 60 100 10", 0, 0, "bytes 20-29 again"),
    (3, "60 30 100 10", "30 70 100 10", 0, 0, "bytes 30-39 again"),
    (3, "70 40 100 10", "40 80 100 10", 0, 0, "new data again"),
    # case 4: the human closes its window step by step
    (4, "80 50 90 10", "50 90 100 10", 0, 0, "rwnd 90"),
    (4, "90 60 80 10", "60 100 100 10", 0, 0, "rwnd 80"),
    (4, "100 70 70 10", "70 110 100 10", 0, 0, "rwnd 70"),
    (4, "110 80 60 10", "80 120 100 10", 0, 0, "rwnd 60"),
    (4, "120 90 50 10", "90 130 100 10", 0, 0, "rwnd 50"),
    (4, "130 100 40 10", "100 140 100 10", 0, 0, "rwnd 40"),
    (4, "140 110 30 10", "110 150 100 10", 0, 0, "rwnd 30"),
    (4, "150 120 20 10", "120 160 100 10", 0, 0, "rwnd 20"),
    (4, "160 130 10 10", "130 170 100 10", 0, 0, "rwnd 10"),
    (4, "170 140 5 10", "140 180 100 5", 0, 0, "rwnd 5: machine sends 5 bytes"),
    (4, "180 145 0 10", "-", 0, 0, "rwnd 0: machine waits"),
    (4, "WAIT", "-", -1, 0, "time runs out for A"),
    (4, "190 145 100 10", "145 200 100 10", -1, 0, "A reopens the window"),
    # case 5
    (5, "220 155 100 10", "ERROR", -1, 1, "seq should be 200"),
    (5, "200 155 100 10", "155 210 100 10", -1, 1, "A sends again"),
    (5, "ERROR", "-", -2, 1, "wrong ERROR"),
    (5, "210 165 100 10", "165 220 100 10", -2, 1, "game goes on"),
]
