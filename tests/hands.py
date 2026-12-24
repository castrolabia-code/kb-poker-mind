"""Historiales de prueba escritos a mano con el formato de exportación de GGPoker."""

CASH_6MAX = """Poker Hand #RC1000000001: Hold'em No Limit ($0.05/$0.10) - 2024/03/01 12:00:00
Table 'RushAndCash100' 6-max Seat #1 is the button
Seat 1: 1a2b3c4d ($10 in chips)
Seat 2: 5e6f7a8b ($12.35 in chips)
Seat 3: Hero ($10 in chips)
Seat 4: 9c0d1e2f ($8.2 in chips)
Seat 5: 3a4b5c6d ($10 in chips)
Seat 6: 7e8f9a0b ($25.1 in chips)
5e6f7a8b: posts small blind $0.05
Hero: posts big blind $0.1
*** HOLE CARDS ***
Dealt to 1a2b3c4d
Dealt to Hero [Ah Kd]
9c0d1e2f: folds
3a4b5c6d: folds
7e8f9a0b: raises $0.15 to $0.25
1a2b3c4d: folds
5e6f7a8b: folds
Hero: raises $0.85 to $1.1
7e8f9a0b: calls $0.85
*** FLOP *** [As 7c 2d]
Hero: bets $0.74
7e8f9a0b: calls $0.74
*** TURN *** [As 7c 2d] [Td]
Hero: checks
7e8f9a0b: bets $2.5
Hero: calls $2.5
*** RIVER *** [As 7c 2d Td] [3h]
Hero: checks
7e8f9a0b: checks
*** SHOWDOWN ***
Hero: shows [Ah Kd] (a pair of Aces)
7e8f9a0b: shows [Qd Jd] (Ace high)
Hero collected $8.3 from pot
*** SUMMARY ***
Total pot $8.73 | Rake $0.43 | Jackpot $0 | Bingo $0 | Fortune $0
Board [As 7c 2d Td 3h]
Seat 3: Hero (big blind) showed [Ah Kd] and won ($8.3) with a pair of Aces
"""

THREE_WAY_ALLIN = """Poker Hand #HD1000000002: Hold'em No Limit ($1/$2) - 2024/03/01 13:00:00
Table 'NLHWhite1' 9-max Seat #9 is the button
Seat 1: Hero ($200 in chips)
Seat 2: bb000001 ($60 in chips)
Seat 5: cc000001 ($350.5 in chips)
Seat 9: dd000001 ($200 in chips)
Hero: posts small blind $1
bb000001: posts big blind $2
*** HOLE CARDS ***
Dealt to Hero [Qs Qh]
cc000001: raises $4 to $6
dd000001: folds
Hero: raises $18 to $24
bb000001: raises $36 to $60 and is all-in
cc000001: raises $140 to $200
Hero: calls $176 and is all-in
*** FLOP *** [2c 7d 9h]
*** TURN *** [2c 7d 9h] [3s]
*** RIVER *** [2c 7d 9h 3s] [Kd]
*** SHOWDOWN ***
Hero: shows [Qs Qh] (a pair of Queens)
bb000001: shows [Ac Ks] (a pair of Kings)
cc000001: shows [Jc Jd] (a pair of Jacks)
bb000001 collected $177 from pot
Hero collected $280 from pot
*** SUMMARY ***
Total pot $460 | Rake $3 | Jackpot $0 | Bingo $0 | Fortune $0
Board [2c 7d 9h 3s Kd]
"""

UNFINISHED = CASH_6MAX.split("*** TURN")[0]
