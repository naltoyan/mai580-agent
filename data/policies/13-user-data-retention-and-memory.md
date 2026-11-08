# User Data Retention and Memory Policy

**Document ID:** POL-13 · **Owner:** Open Data Analytics Unit · **Version:** 1.0 · **Effective:** 1 March 2026

> Internal policy for the Saudi Open Data Analyst project.

## What is stored

- **User profile (long-term store).** For each user ID: the indicators they track, the countries they focus on, and how they want results presented. Nothing else.
- **Conversation history (checkpointer).** The messages and intermediate state of each thread.

## What is not stored

Personal data (POL-03), names, job titles, and any facts inferred rather than stated by the user are never written to the profile.

## Retention

Profiles are kept until the user deletes them. Conversation threads are kept for 90 days and then deleted.

## Right to delete

The /forget command deletes the user's profile immediately. Users may also ask for their conversation threads to be deleted.

## Access and isolation

A user's profile is read and written only under their own user ID, which is set by the application after login and never taken from the conversation. One user's profile is never shown to another user.
