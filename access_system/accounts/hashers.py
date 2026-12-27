from django.contrib.auth.hashers import ScryptPasswordHasher


class Scrypt(ScryptPasswordHasher):
    """scrypt с теми же параметрами, что были до перехода на Django: старые пароли продолжают подходить."""

    work_factor = 2**15
    parallelism = 1
    # По умолчанию OpenSSL даёт 32 МБ, а при work_factor 2**15 нужно чуть больше.
    maxmem = 64 * 1024 * 1024
