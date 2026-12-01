"""Shared password hashing policy for registered and provisioned accounts."""
from argon2 import PasswordHasher, Type

passwords = PasswordHasher(time_cost=2, memory_cost=19 * 1024, parallelism=1, type=Type.ID)
