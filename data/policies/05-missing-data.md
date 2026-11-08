# Missing Data Policy

**Document ID:** POL-05 · **Owner:** Open Data Analytics Unit · **Version:** 1.4 · **Effective:** 1 March 2026

> Internal policy for the Saudi Open Data Analyst project.

## Detection

Always run inspect_dataframe on a fetched table before any analysis. List the missing years for each country. A value of null, an empty cell, or a year absent from the series all count as missing.

## No silent filling

Never interpolate, extrapolate, carry forward or otherwise fill a missing value without telling the user. In charts, show a missing year as a gap in the line, not as a joined line.

## Minimum coverage

If a series has values for less than 70% of the requested years, do not compute a trend, average or growth rate for it. Report the coverage and propose a shorter period where coverage is complete.

## Comparisons between countries

Compare countries only over the years that all of them have data for (the common period). State the common period explicitly, for example: "Compared over 2015–2022, the latest year available for all three countries."

## Reporting gaps

Every answer that uses a series with gaps must say which years are missing and for which countries. Example: "2023 renewable energy values are not yet available for SAU, ARE or QAT."
