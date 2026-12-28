import struct
import zlib


def write_dbf(path, rows):
    """Gera exclusivamente dados sintéticos em dBASE III para testar o parser real."""
    fields = list(rows[0])
    sizes = {field: max(1, max(len(row[field]) for row in rows)) for field in fields}
    header_size = 32 + 32 * len(fields) + 1
    record_size = 1 + sum(sizes.values())
    header = bytearray(32)
    header[0:4] = bytes([3, 126, 9, 15])
    struct.pack_into('<IHH', header, 4, len(rows), header_size, record_size)
    with path.open('wb') as output:
        output.write(header)
        for field in fields:
            descriptor = bytearray(32)
            descriptor[: len(field)] = field.encode('ascii')
            descriptor[11] = ord('C')
            descriptor[16] = sizes[field]
            output.write(descriptor)
        output.write(b'\r')
        for row in rows:
            output.write(b' ')
            for field in fields:
                output.write(row[field].ljust(sizes[field], b' '))
        output.write(b'\x1a')


def synthetic_dbc(dbf):
    """Emite apenas literais DCL; não é um compressor de produção.

    Formato: cabeçalho DBF + CRC + fluxo implode. O marcador final usa
    comprimento 519 (símbolo 15 + 255), conforme blast.c de Mark Adler.
    Portado de `tests/conftest.py` do sia-sus-datasource (na época sia-sus-gateway),
    conforme docs/validation.md de lá.
    """
    header_size = int.from_bytes(dbf[8:10], 'little')
    body = dbf[header_size:]
    bits = []
    for byte in body:
        bits.append(0)
        bits.extend((byte >> shift) & 1 for shift in range(8))
    bits.extend([1] + [0] * 7 + [1] * 8)
    bits.extend([0] * (-len(bits) % 8))
    payload = bytes(sum(bits[i + j] << j for j in range(8)) for i in range(0, len(bits), 8))
    return dbf[:header_size] + struct.pack('<I', zlib.crc32(body)) + b'\x00\x04' + payload
