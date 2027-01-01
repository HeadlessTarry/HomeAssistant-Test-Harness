# 🎯 `jump_to_next` lands on the earliest moment that matches every argument

> **Status:** Active
> **Date:** 2027-01

## 🧩 Context

`jump_to_next` applied its arguments one after another (month, day of month, weekday, then time of day) to the UTC fake time, and set the time of day on the local date of the result. When the UTC and local dates differed, the jump landed on the wrong day. The steps also skipped valid targets: from 1 July, `month="Jul", day_of_month=15` went to the following year. See [issue 369](https://github.com/HeadlessTarry/HomeAssistant-Test-Harness/issues/369).

## ✅ Decision

`jump_to_next` moves to the earliest local moment, at or after the current fake time, that matches every given argument. Arguments left out are free. A spring-forward gap still ahead on the first matching date raises `ValueError` when that date offers no other match; a repeated fall-back time resolves to the next upcoming occurrence.

## 🚫 Rejected options

- **Keep the constraint order, applied to local time:** fixes the wrong day, but each step still decides without knowing the later ones, so valid targets are still skipped.
- **Carry unspecified components over from the current time:** makes the landing depend on what earlier tests in the session did.
- **Strictly after the current time:** excludes a target the clock is already on. Scope is limited to at-or-after.

## ⚖️ Consequences

Breaking changes for callers:

- Unspecified components are no longer preserved: `day="Monday"` lands on 00:00:00.
- A current time that already matches does not move, so repeating a jump does not reach the next day.
- Day arguments given together must match together, and a month that lacks the requested day is skipped rather than clamped.

## 🖥️ Platforms and limitations

Applies to both the container and the unit test environment. Matching is to the whole second.
