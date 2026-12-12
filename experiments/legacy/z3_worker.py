"""Run an EdTable model exported by compare.py on Python 3.8 x86."""

import json
import struct
import sys
import time

import psutil
import z3


def build(data):
    solver = z3.Solver()
    bits = []
    for index, maximum in enumerate(data["bounds"]):
        # The fairness variable is an integer. All other variables are Boolean.
        digits = [(z3.Bool(f"v{index}_{n}"), 1 << n) for n in range(maximum.bit_length())]
        bits.append(digits)
        if maximum > 1:
            solver.add(z3.PbLe(digits, maximum))

    def literal(index):
        (digit,) = bits[index if index >= 0 else -index - 1]
        return digit[0] if index >= 0 else z3.Not(digit[0])

    def weighted(terms):
        return [(bit, weight * scale) for i, weight in terms for bit, scale in bits[i]]

    for guards, kind, args in data["constraints"]:
        if kind == "linear":
            terms, low, high = args
            values = weighted(terms)
            if low == high:
                clause = z3.PbEq(values, low)
            elif low == -(2**63):
                clause = z3.PbLe(values, high)
            elif high == 2**63 - 1:
                clause = z3.PbGe(values, low)
            else:
                clause = z3.And(z3.PbGe(values, low), z3.PbLe(values, high))
        elif kind == "max":
            target, sources = args
            clause = literal(target) == z3.Or([literal(i) for i in sources])
        else:
            literals = [literal(i) for i in args]
            if kind == "exactly_one":
                clause = z3.PbEq([(v, 1) for v in literals], 1)
            elif kind == "at_most_one":
                clause = z3.AtMost(*literals, 1)
            elif kind == "bool_and":
                clause = z3.And(literals)
            elif kind == "bool_or":
                clause = z3.Or(literals)
            else:
                raise ValueError(kind)
        if guards:
            clause = z3.Implies(z3.And([literal(i) for i in guards]), clause)
        solver.add(clause)
    return solver, bits, weighted(data["objective"])


def solve(data):
    started = time.perf_counter()
    solver, bits, objective = build(data)
    search = time.perf_counter()
    deadline = search + data["limit"]
    best = None
    score = None
    upper = sum(max(0, weight) * data["bounds"][i] for i, weight in data["objective"])
    maximum = upper
    target = maximum
    status = "UNKNOWN"
    while time.perf_counter() < deadline:
        remaining = deadline - time.perf_counter()
        # Reserve time for a feasible schedule if proving the maximum is too hard.
        budget = remaining / 2 if target == maximum else remaining
        solver.set(timeout=max(1, int(budget * 1000)))
        solver.push()
        if target == maximum:
            # At the theoretical maximum every nonzero term must be at its best.
            for index, weight in data["objective"]:
                if weight:
                    value = data["bounds"][index] if weight > 0 else 0
                    for bit, scale in bits[index]:
                        solver.add(bit if value & scale else z3.Not(bit))
        elif target is not None:
            solver.add(z3.PbGe(objective, target))
        result = solver.check()
        candidate = solver.model() if result == z3.sat else None
        solver.pop()
        if result == z3.unknown:
            if target == maximum and best is None:
                target = None
                continue
            break
        if result == z3.unsat:
            if target is None:
                status = "INFEASIBLE"
                break
            upper = target - 1
        else:
            best = candidate
            score = sum(w for bit, w in objective if z3.is_true(best.eval(bit)))
            status = "FEASIBLE"
        if score is not None and score >= upper:
            status = "OPTIMAL"
            break
        target = None if score is None else (score + upper + 1) // 2

    elapsed = time.perf_counter() - search
    chosen = []
    if best is not None:
        chosen = [i for i in data["places"] if z3.is_true(best.eval(bits[i][0][0]))]
    return dict(
        status=status,
        score=score,
        upper=upper,
        chosen=chosen,
        build=search - started,
        search=elapsed,
        bits=8 * struct.calcsize("P"),
        peak_mib=psutil.Process().memory_info().peak_wset / 2**20,
        version=z3.get_version_string(),
    )


if __name__ == "__main__":
    result = solve(json.load(sys.stdin))
    if sys.argv[1:] == ["--demo"]:
        count = len(result.pop("chosen"))
        print("Lessons:", count)
        print(json.dumps(result, indent=2))
        if (result["bits"], result["status"], result["score"], count) != (32, "OPTIMAL", 1700, 112):
            sys.exit("FAIL: unexpected demo result")
        print("PASS")
    else:
        print(json.dumps(result))
