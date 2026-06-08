#!/usr/bin/env python3
"""Convert Professional Composer document files to MusicXML.

This standalone script is intended for clean public distribution. It contains
only the document parser/exporter needed to read saved Professional Composer
documents and write MusicXML.
"""

from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

# Document parser
pm_FIXED_GLOBALS_SIZE = 798
pm_PRINT_OR_LAYOUT_BLOCK_SIZE = 120
pm_STAFF_MEMBER_RECORD_SIZE = 58
pm_STAFF_RECORD_PAIR_SIZE = pm_STAFF_MEMBER_RECORD_SIZE * 2
pm_PER_STAFF_TRAILER_SIZE = 3
pm_SIDE_RECORD_HEADER_SIZE = 20
pm_TITLE_PAGE_OFFSET = 132
pm_METRONOME_MARKING_OFFSET = 786
pm_TITLE_PAGE_FIELDS = [('title', 0, 130), ('subtitle', 130, 130), ('composer', 260, 66), ('date', 326, 66), ('other', 392, 256)]
pm_PAGE_TEXT_FIELDS = ('left', 'center', 'right')
pm_MUSICXML_BEAT_UNITS = {'double_whole': 'breve', 'whole': 'whole', 'half': 'half', 'quarter': 'quarter', 'eighth': 'eighth', 'sixteenth': '16th', 'thirty_second': '32nd', 'sixty_fourth': '64th', 'one_twenty_eighth': '128th'}
pm_OBSERVED_MIDDLE_C_POSITION = 42
pm_DIATONIC_STEPS = ['C', 'D', 'E', 'F', 'G', 'A', 'B']
pm_DIATONIC_STEP_SEMITONES = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
pm_DURATION_TICKS = {128: ('double_whole', 7680), 129: ('whole', 3840), 130: ('half', 1920), 131: ('quarter', 960), 132: ('eighth', 480), 133: ('sixteenth', 240), 134: ('thirty_second', 120), 135: ('sixty_fourth', 60), 136: ('one_twenty_eighth', 30), 123: ('duration_unit_15', 15)}
pm_ACCIDENTAL_SYMBOLS = {152: ('flat', -1), 153: ('natural', 0), 154: ('sharp', 1)}
pm_CLEF_SYMBOLS = {221: {'name': 'clef_symbol_dd', 'pitch_reference_position': 55, 'draw_reference_position': 67, 'candidate_name': 'treble_8va', 'candidate_musicxml_clef': {'sign': 'G', 'line': 2, 'octave_change': 1}}, 222: {'name': 'clef_symbol_de', 'pitch_reference_position': 48, 'draw_reference_position': 60, 'candidate_name': 'treble', 'candidate_musicxml_clef': {'sign': 'G', 'line': 2}}, 223: {'name': 'clef_symbol_df', 'pitch_reference_position': 41, 'draw_reference_position': 53, 'candidate_name': 'tenor', 'candidate_musicxml_clef': {'sign': 'C', 'line': 4}}, 224: {'name': 'clef_symbol_e0', 'pitch_reference_position': 42, 'draw_reference_position': 54, 'candidate_name': 'alto', 'candidate_musicxml_clef': {'sign': 'C', 'line': 3}}, 225: {'name': 'clef_symbol_e1', 'pitch_reference_position': 40, 'draw_reference_position': 52, 'candidate_name': 'treble_8vb', 'candidate_musicxml_clef': {'sign': 'G', 'line': 2, 'octave_change': -1}}, 226: {'name': 'clef_symbol_e2', 'pitch_reference_position': 29, 'draw_reference_position': 41, 'candidate_name': 'bass', 'candidate_musicxml_clef': {'sign': 'F', 'line': 4}}, 227: {'name': 'clef_symbol_e3', 'pitch_reference_position': 36, 'draw_reference_position': 48, 'candidate_name': 'bass_8vb', 'candidate_musicxml_clef': {'sign': 'F', 'line': 4, 'octave_change': -1}}, 228: {'name': 'clef_symbol_e4', 'pitch_reference_position': 48, 'draw_reference_position': 60, 'candidate_name': 'percussion', 'candidate_musicxml_clef': {'sign': 'percussion', 'line': 2}}}
pm_CLEF_SELECTOR_TO_SYMBOL = {0: 221, 1: 222, 2: 223, 3: 224, 4: 225, 5: 226, 6: 227, 7: 228}
pm_CLEF_SELECTOR_BYTES = {value: {'selector_hex': f'{value:02x}', 'name': f'clef_selector_{value}', 'note': 'low three-bit clef selector from the packed stream state byte; standalone low one-byte forms are seen in the controlled clefs sample'} for value in range(8)}
pm_EVENT_CLASSES = [(81, 101, 'mapped_symbol_group_a'), (102, 122, 'mapped_symbol_group_b'), (137, 146, 'tuple_or_scale_digit'), (147, 150, 'small_symbol_group'), (151, 156, 'ornament_or_mark'), (157, 167, 'high_symbol_group'), (168, 201, 'notation_symbol_group'), (202, 220, 'duration_modifier_or_symbol'), (229, 238, 'meter_digit'), (239, 254, 'notation_symbol_group')]

def pm_be16(data: bytes, off: int) -> int | None:
    if off + 2 > len(data):
        return None
    return int.from_bytes(data[off:off + 2], 'big')

def pm_signed_be16(data: bytes, off: int) -> int | None:
    if off + 2 > len(data):
        return None
    return int.from_bytes(data[off:off + 2], 'big', signed=True)

def pm_read_pstring(data: bytes, off: int) -> str:
    if off >= len(data):
        return ''
    length = data[off]
    end = min(off + 1 + length, len(data))
    return data[off + 1:end].decode('macroman', errors='replace')

def pm_read_pstring_field(data: bytes, off: int, capacity: int | None=None) -> tuple[dict, int]:
    if off >= len(data):
        return ({'offset': off, 'length': 0, 'text': '', 'truncated': True}, off)
    length = data[off]
    max_payload = len(data) - off - 1
    if capacity is not None:
        max_payload = min(max_payload, max(0, capacity - 1))
    payload_length = min(length, max_payload)
    end = off + 1 + payload_length
    return ({'offset': off, 'length': length, 'text': data[off + 1:end].decode('macroman', errors='replace'), 'truncated': payload_length != length, **({'capacity': capacity} if capacity is not None else {})}, off + 1 + length)

def pm_decode_title_page(data: bytes) -> dict:
    fields = {}
    nonempty = False
    for name, relative_offset, capacity in pm_TITLE_PAGE_FIELDS:
        field, _next_offset = pm_read_pstring_field(data, pm_TITLE_PAGE_OFFSET + relative_offset, capacity)
        fields[name] = field
        if field['text'].strip():
            nonempty = True
    return {'offset': pm_TITLE_PAGE_OFFSET, 'size': 648, 'fields': fields, 'nonempty': nonempty}

def pm_decode_page_text_block(block: dict, kind: str) -> dict:
    try:
        payload = bytes.fromhex(block.get('payload_hex', ''))
    except ValueError:
        payload = b''
    result = {'kind': kind, 'label': block.get('label', ''), 'offset': block.get('offset'), 'length': block.get('length'), 'payload_offset': block.get('payload_offset'), 'flag_byte': payload[0] if payload else None, 'flip_odd_even': bool(payload and payload[0]), 'fields': {}, 'nonempty': False}
    cursor = 1 if payload else 0
    for name in pm_PAGE_TEXT_FIELDS:
        field, cursor = pm_read_pstring_field(payload, cursor)
        result['fields'][name] = field
        if field['text'].strip():
            result['nonempty'] = True
    result['trailing_hex'] = payload[cursor:].hex(' ') if cursor < len(payload) else ''
    return result

def pm_decode_document_text(data: bytes, var_blocks: list[dict]) -> dict:
    header_block = var_blocks[0] if len(var_blocks) > 0 else {}
    footer_block = var_blocks[1] if len(var_blocks) > 1 else {}
    title_page = pm_decode_title_page(data)
    header = pm_decode_page_text_block(header_block, 'header')
    footer = pm_decode_page_text_block(footer_block, 'footer')
    return {'title_page': title_page, 'header': header, 'footer': footer, 'nonempty': any((section.get('nonempty') for section in (title_page, header, footer)))}

def pm_decode_metronome_marking(data: bytes) -> dict:
    beat_unit_byte = data[pm_METRONOME_MARKING_OFFSET] if len(data) > pm_METRONOME_MARKING_OFFSET else 0
    aux_byte = data[pm_METRONOME_MARKING_OFFSET + 1] if len(data) > pm_METRONOME_MARKING_OFFSET + 1 else 0
    per_minute = pm_be16(data, pm_METRONOME_MARKING_OFFSET + 2)
    duration_info = pm_DURATION_TICKS.get(beat_unit_byte)
    duration_name = duration_info[0] if duration_info else None
    result = {'offset': pm_METRONOME_MARKING_OFFSET, 'beat_unit_byte': beat_unit_byte, 'beat_unit_hex': f'{beat_unit_byte:02x}', 'aux_byte': aux_byte, 'aux_hex': f'{aux_byte:02x}', 'per_minute': per_minute, 'nonempty': bool(duration_info and per_minute)}
    if duration_name:
        result['duration_name'] = duration_name
        result['musicxml_beat_unit'] = pm_MUSICXML_BEAT_UNITS.get(duration_name)
    return result

def pm_decode_accidental_symbol(value: int) -> dict | None:
    symbol = pm_ACCIDENTAL_SYMBOLS.get(value)
    if symbol is None:
        return None
    name, alter = symbol
    return {'hex': f'{value:02x}', 'name': name, 'alter': alter}

def pm_diatonic_pitch_from_position(position: int, alter: int=0) -> dict:
    delta = position - pm_OBSERVED_MIDDLE_C_POSITION
    octave_delta, step_index = divmod(delta, len(pm_DIATONIC_STEPS))
    step = pm_DIATONIC_STEPS[step_index]
    octave = 4 + octave_delta
    chromatic_delta = octave_delta * 12 + pm_DIATONIC_STEP_SEMITONES[step] + alter
    pitch = {'step': step, 'octave': octave, 'diatonic_delta': delta, 'chromatic_delta': chromatic_delta}
    if alter:
        pitch['alter'] = alter
    return pitch

def pm_decode_staff_position_symbol_pair(chunk: bytes, offset: int, role: str) -> dict | None:
    if offset + 2 > len(chunk):
        return None
    position = chunk[offset]
    symbol = chunk[offset + 1]
    pair = {'role': role, 'record_offset': offset, 'record_offset_hex': f'{offset:02x}', 'position_byte': position, 'position_hex': f'{position:02x}', 'symbol_byte': symbol, 'symbol_hex': f'{symbol:02x}'}
    accidental = pm_decode_accidental_symbol(symbol)
    if accidental is not None:
        pair['accidental'] = accidental
        pair['pitch'] = pm_diatonic_pitch_from_position(position, accidental['alter'])
    else:
        pair['pitch'] = pm_diatonic_pitch_from_position(position)
    return pair

def pm_decode_staff_tail_fields(chunk: bytes) -> dict:
    position_symbol_pairs = []
    role_offsets = (('range_high', 46), ('range_low', 48), ('transpose', 50))
    named_pairs = {}
    for role, offset in role_offsets:
        pair = pm_decode_staff_position_symbol_pair(chunk, offset, role)
        if pair is None:
            continue
        position_symbol_pairs.append(pair)
        named_pairs[role] = pair
    transpose = named_pairs.get('transpose')
    musicxml_transpose = None
    if transpose and (pitch := transpose.get('pitch')):
        musicxml_transpose = {'diatonic': pitch['diatonic_delta'], 'chromatic': pitch['chromatic_delta'], 'step': pitch['step'], 'octave': pitch['octave'], **({'alter': pitch['alter']} if 'alter' in pitch else {})}
    return {'lead_word': pm_signed_be16(chunk, 44), 'position_symbol_pairs': position_symbol_pairs, **named_pairs, **({'musicxml_transpose': musicxml_transpose} if musicxml_transpose else {}), 'word_34': pm_signed_be16(chunk, 52), 'word_36': pm_signed_be16(chunk, 54), 'word_38': pm_signed_be16(chunk, 56)}

def pm_normalize_initial_state_value(value: int) -> int:
    """Match Display's signed-byte normalization for packed stream state."""
    signed = value if value < 128 else value - 256
    if signed < 0:
        return -signed + 128
    return signed

def pm_decode_key_signature_selector(value: int) -> dict | None:
    state_value = pm_normalize_initial_state_value(value)
    key_group = state_value // 8
    if 0 <= key_group <= 7:
        fifths = key_group
    elif 8 <= key_group <= 14:
        fifths = -(key_group - 7)
    else:
        return None
    if fifths > 0:
        accidental_type = 'sharp'
    elif fifths < 0:
        accidental_type = 'flat'
    else:
        accidental_type = 'none'
    return {'selector_hex': f'{value:02x}', 'normalized_state_value': state_value, 'key_group': key_group, 'clef_selector_low_bits': state_value % 8, 'fifths': fifths, 'accidental_type': accidental_type, 'accidental_count': abs(fifths)}

def pm_decode_clef_selector(value: int) -> dict | None:
    selector = pm_CLEF_SELECTOR_BYTES.get(value)
    if selector is None:
        return None
    result = dict(selector)
    symbol_value = pm_CLEF_SELECTOR_TO_SYMBOL[value]
    symbol = pm_CLEF_SYMBOLS[symbol_value]
    result.update({'mapped_symbol_byte': symbol_value, 'mapped_symbol_hex': f'{symbol_value:02x}', 'mapped_symbol_name': symbol['name'], 'pitch_reference_position': symbol['pitch_reference_position'], 'draw_reference_position': symbol['draw_reference_position'], 'candidate_name': symbol['candidate_name'], 'candidate_musicxml_clef': symbol['candidate_musicxml_clef'], 'mapping_note': "Selector-to-symbol mapping follows 0022_Display:0x3BDE's 0xDD + (state % 8) conversion, with labels checked against the controlled clefs and Chinese Samba MacPaint exports."})
    return result

def pm_decode_initial_state_byte(value: int) -> dict | None:
    key_signature = pm_decode_key_signature_selector(value)
    if key_signature is None:
        return None
    state_value = pm_normalize_initial_state_value(value)
    clef_selector = pm_decode_clef_selector(state_value % 8)
    return {'raw_hex': f'{value:02x}', 'raw_value': value, 'normalized_value': state_value, 'key_signature': key_signature, 'clef_selector': clef_selector}

def pm_decode_time_signature_payload(payload: bytes) -> dict | None:
    if len(payload) < 5:
        return None
    digits = []
    for value in payload[1:5]:
        if not 229 <= value <= 238:
            return None
        digits.append(value - 229)
    raw_beats = digits[0] * 10 + digits[1]
    raw_beat_type = digits[2] * 10 + digits[3]
    result = {'raw_digits': ''.join((str(digit) for digit in digits)), 'raw_beats': raw_beats, 'raw_beat_type': raw_beat_type}
    if raw_beats == 0 and raw_beat_type == 0:
        result.update({'beats': 4, 'beat_type': 4, 'symbol': 'common'})
    elif raw_beats == 1 and raw_beat_type == 0:
        result.update({'beats': 2, 'beat_type': 2, 'symbol': 'cut'})
    elif raw_beats > 0 and raw_beat_type > 0:
        result.update({'beats': raw_beats, 'beat_type': raw_beat_type})
    else:
        return None
    return result

def pm_parse_staff_member(data: bytes, start: int) -> dict:
    chunk = data[start:start + pm_STAFF_MEMBER_RECORD_SIZE]
    return {'offset': start, 'name': pm_read_pstring(data, start), 'abbreviation': pm_read_pstring(data, start + 32), 'raw_prefix_hex': chunk[:16].hex(' '), 'raw_tail_hex': chunk[44:].hex(' '), 'tail_fields': pm_decode_staff_tail_fields(chunk)}

def pm_read_var_block(data: bytes, off: int, label: str) -> tuple[dict, int]:
    length = pm_be16(data, off)
    if length is None:
        return ({'label': label, 'offset': off, 'truncated': True}, len(data))
    payload_start = off + 2
    payload_end = min(payload_start + length, len(data))
    return ({'label': label, 'offset': off, 'length': length, 'payload_offset': payload_start, 'payload_hex': data[payload_start:payload_end].hex(' '), 'truncated': payload_end < payload_start + length}, payload_start + length)

def pm_classify_event_byte(value: int) -> tuple[str, str | None, int | None]:
    if value == 255:
        return ('stream_separator', 'ff_separator', None)
    if value == 126:
        return ('escape_prefix', 'skip_next_prefix', None)
    if value == 127:
        return ('event_placeholder', 'inserted_joiner_or_placeholder', None)
    if value in pm_DURATION_TICKS:
        name, ticks = pm_DURATION_TICKS[value]
        return ('duration', name, ticks)
    if value == 0:
        return ('pitch_or_rest', 'rest_or_lowest_position', None)
    if 1 <= value <= 80:
        name = 'observed_middle_c' if value == 42 else 'pitch_or_position'
        return ('pitch_or_position', name, None)
    if value == 178:
        return ('duration_modifier', 'augmentation_dot', None)
    if value == 179:
        return ('duration_modifier', 'double_augmentation_dot', None)
    if value in pm_ACCIDENTAL_SYMBOLS:
        name, _alter = pm_ACCIDENTAL_SYMBOLS[value]
        return ('accidental', name, None)
    if value in pm_CLEF_SYMBOLS:
        return ('clef_symbol', pm_CLEF_SYMBOLS[value]['name'], None)
    if value in (124, 125):
        return ('notation_symbol_group', None, None)
    for start, end, class_name in pm_EVENT_CLASSES:
        if start <= value <= end:
            if class_name == 'meter_digit':
                return (class_name, f'digit_{value - 229}', None)
            return (class_name, None, None)
    return ('unknown', None, None)

def pm_tokenize_event_payload(payload: bytes, payload_base_offset: int) -> list[dict]:
    tokens = []
    for index, value in enumerate(payload):
        class_name, name, ticks = pm_classify_event_byte(value)
        token = {'index': index, 'offset': payload_base_offset + index, 'value': value, 'hex': f'{value:02x}', 'class': class_name}
        if name is not None:
            token['name'] = name
        if ticks is not None:
            token['ticks'] = ticks
        if value in pm_CLEF_SYMBOLS:
            clef = pm_CLEF_SYMBOLS[value]
            token['pitch_reference_position'] = clef['pitch_reference_position']
            token['draw_reference_position'] = clef['draw_reference_position']
            token['candidate_name'] = clef['candidate_name']
            token['candidate_musicxml_clef'] = clef['candidate_musicxml_clef']
        tokens.append(token)
    return tokens

def pm_tokenize_side_payload(payload: bytes, payload_base_offset: int) -> list[dict]:
    return [{'index': index, 'offset': payload_base_offset + index, 'value': value, 'hex': f'{value:02x}', 'class': 'side_payload_byte'} for index, value in enumerate(payload)]

def pm_parse_side_payload_records(payload: bytes, payload_base_offset: int) -> tuple[list[dict], str]:
    records = []
    cursor = 0
    while cursor < len(payload):
        if cursor + pm_SIDE_RECORD_HEADER_SIZE > len(payload):
            return (records, payload[cursor:].hex(' '))
        payload_length = pm_be16(payload, cursor + 2)
        if payload_length is None:
            return (records, payload[cursor:].hex(' '))
        record_length = pm_SIDE_RECORD_HEADER_SIZE + payload_length
        record_end = cursor + record_length
        if record_end > len(payload):
            return (records, payload[cursor:].hex(' '))
        header = payload[cursor:cursor + pm_SIDE_RECORD_HEADER_SIZE]
        body = payload[cursor + pm_SIDE_RECORD_HEADER_SIZE:record_end]
        header_words = [pm_signed_be16(header, offset) for offset in range(0, pm_SIDE_RECORD_HEADER_SIZE, 2)]
        header_words_hex = [f'0x{pm_be16(header, offset):04X}' for offset in range(0, pm_SIDE_RECORD_HEADER_SIZE, 2)]
        scope_or_staff_byte = header[0]
        record_kind_byte = header[1]
        tag_byte = header[18]
        aux_byte = header[19]
        bounding_rect = {'top': header_words[2], 'left': header_words[3], 'bottom': header_words[4], 'right': header_words[5]}
        records.append({'index': len(records), 'offset': payload_base_offset + cursor, 'length': record_length, 'header_size': pm_SIDE_RECORD_HEADER_SIZE, 'header_bytes_hex': header.hex(' '), 'header_words': header_words, 'header_words_hex': header_words_hex, 'placement_or_owner_word': header_words[0], 'scope_or_staff_byte': scope_or_staff_byte, 'record_kind_byte': record_kind_byte, 'payload_length': payload_length, 'bounding_rect': bounding_rect, 'has_bounding_rect': any(bounding_rect.values()), 'placement_words': header_words[6:9], 'placement_words_hex': header_words_hex[6:9], 'tag_byte': tag_byte, 'aux_byte': aux_byte, 'tag_word': header_words[9], 'tag_word_hex': header_words_hex[9], 'payload_offset': payload_base_offset + cursor + pm_SIDE_RECORD_HEADER_SIZE, 'payload_hex': body.hex(' '), 'payload_macroman': body.decode('macroman', errors='replace')})
        cursor = record_end
    return (records, '')

def pm_parse_event_blocks(data: bytes, off: int) -> tuple[list[dict], str]:
    blocks = []
    index = 0
    while off < len(data):
        if off + 4 > len(data):
            return (blocks, data[off:].hex(' '))
        length_a = pm_be16(data, off)
        length_b = pm_be16(data, off + 2)
        assert length_a is not None and length_b is not None
        payload_start = off + 4
        payload_len = length_a + length_b
        payload_end = payload_start + payload_len
        if payload_end > len(data):
            return (blocks, data[off:].hex(' '))
        payload = data[payload_start:payload_end]
        payload_a = payload[:length_a]
        payload_b = payload[length_a:]
        block = {'index': index, 'offset': off, 'length_a': length_a, 'length_b': length_b, 'payload_size': payload_len, 'payload_hex': payload.hex(' '), 'payload_a_hex': payload_a.hex(' '), 'payload_b_hex': payload_b.hex(' '), 'tokens': pm_tokenize_event_payload(payload_a, payload_start)}
        if payload_b:
            side_records, side_trailing = pm_parse_side_payload_records(payload_b, payload_start + length_a)
            block['side_payload_tokens'] = pm_tokenize_side_payload(payload_b, payload_start + length_a)
            block['side_payload_records'] = side_records
            block['side_payload_trailing_hex'] = side_trailing
        if length_a >= 1:
            initial_state = pm_decode_initial_state_byte(payload_a[0])
            if initial_state is not None:
                block['initial_state'] = initial_state
            key_signature = pm_decode_key_signature_selector(payload_a[0])
            if key_signature is not None:
                block['key_signature'] = key_signature
            time_signature = pm_decode_time_signature_payload(payload_a)
            if time_signature is not None:
                block['time_signature'] = time_signature
        blocks.append(block)
        off = payload_end
        index += 1
    clef_selector_values = {block['tokens'][0]['value'] for block in blocks if block['length_a'] == 1 and block['tokens'] and (block['tokens'][0]['value'] in pm_CLEF_SELECTOR_BYTES)}
    has_clef_selector_run = len(clef_selector_values.intersection({0, 2, 3, 4, 5, 6, 7})) >= 4
    if has_clef_selector_run:
        for block in blocks:
            if block['length_a'] != 1 or not block['tokens']:
                continue
            clef_selector = pm_decode_clef_selector(block['tokens'][0]['value'])
            if clef_selector is not None:
                block['clef_selector'] = clef_selector
    return (blocks, '')

def pm_parse_musi(path: Path) -> dict:
    data = path.read_bytes()
    format_marker = data[0] if len(data) > 0 else None
    format_version = data[1] if len(data) > 1 else None
    staff_count = data[2] if len(data) > 2 else 0
    print_block_offset = pm_FIXED_GLOBALS_SIZE
    var_blocks_offset = print_block_offset + pm_PRINT_OR_LAYOUT_BLOCK_SIZE
    var_blocks = []
    off = var_blocks_offset
    for label in ('variable_block_1', 'variable_block_2'):
        block, off = pm_read_var_block(data, off, label)
        var_blocks.append(block)
    document_text = pm_decode_document_text(data, var_blocks)
    metronome_marking = pm_decode_metronome_marking(data)
    staff_records_offset = off
    staff_records = []
    for index in range(staff_count):
        staff_off = staff_records_offset + index * pm_STAFF_RECORD_PAIR_SIZE
        if staff_off + pm_STAFF_RECORD_PAIR_SIZE <= len(data):
            staff_records.append({'index': index + 1, 'offset': staff_off, 'primary': pm_parse_staff_member(data, staff_off), 'merged': pm_parse_staff_member(data, staff_off + pm_STAFF_MEMBER_RECORD_SIZE)})
    per_staff_arrays_offset = staff_records_offset + staff_count * pm_STAFF_RECORD_PAIR_SIZE
    staff_word_array = data[per_staff_arrays_offset:per_staff_arrays_offset + staff_count * 2]
    staff_layout_map = [pm_signed_be16(staff_word_array, index * 2) for index in range(len(staff_word_array) // 2)]
    staff_byte_array_offset = per_staff_arrays_offset + staff_count * 2
    staff_byte_array = data[staff_byte_array_offset:staff_byte_array_offset + staff_count]
    event_offset = staff_byte_array_offset + staff_count
    event_blocks, trailing_event_bytes = pm_parse_event_blocks(data, event_offset)
    return {'path': str(path), 'size': len(data), 'format_marker': format_marker, 'format_version': format_version, 'format_word_legacy_view': pm_be16(data, 0), 'staff_count': staff_count, 'header_bytes_hex': data[:32].hex(' '), 'fixed_globals_size': pm_FIXED_GLOBALS_SIZE, 'print_or_layout_block_offset': print_block_offset, 'print_or_layout_block_size': pm_PRINT_OR_LAYOUT_BLOCK_SIZE, 'variable_blocks_offset': var_blocks_offset, 'variable_blocks': var_blocks, 'document_text': document_text, 'metronome_marking': metronome_marking, 'staff_records_offset': staff_records_offset, 'staff_member_record_size': pm_STAFF_MEMBER_RECORD_SIZE, 'staff_record_pair_size': pm_STAFF_RECORD_PAIR_SIZE, 'staff_records': staff_records, 'staff_word_array_offset': per_staff_arrays_offset, 'staff_word_array_hex': staff_word_array.hex(' '), 'staff_layout_map': staff_layout_map, 'staff_byte_array_offset': staff_byte_array_offset, 'staff_byte_array_hex': staff_byte_array.hex(' '), 'staff_byte_array_values': list(staff_byte_array), 'event_stream_offset': event_offset, 'event_stream_size': len(data) - event_offset, 'event_blocks': event_blocks, 'trailing_event_bytes_hex': trailing_event_bytes}

# Score model
sm_OBSERVED_MIDDLE_C_POSITION = 42
sm_DIATONIC_STEPS = ['C', 'D', 'E', 'F', 'G', 'A', 'B']
sm_TREBLE_CLEF = {'sign': 'G', 'line': 2}
sm_BASS_CLEF = {'sign': 'F', 'line': 4}
sm_ACCIDENTAL_SYMBOLS = {'98': {'name': 'flat', 'alter': -1}, '99': {'name': 'natural', 'alter': 0}, '9A': {'name': 'sharp', 'alter': 1}}
sm_BASS_CLEF_EXACT_LABELS = {'bass', 'basses', 'db'}
sm_BASS_CLEF_PHRASES = {'acoustic bass', 'b guit', 'bass bone', 'bass guitar', 'bass trom', 'contrabassoon', 'double bass', 'd b', 'd bass', 'electric bass', 'string bass'}
sm_BASS_CLEF_WORDS = {'bassoon', 'bssn', 'cello', 'euphonium', 'timp', 'timpani', 'trom', 'trombone', 'tuba', 'vcl', 'violoncello'}
sm_GROUPING_MENU_ITEMS = {1: {'kind': 'beam', 'name': 'Beam'}, 2: {'kind': 'triplet', 'name': 'Triplet'}, 3: {'kind': 'tuplet', 'name': 'Tuplet'}, 4: {'kind': 'slur', 'name': 'Slur'}, 5: {'kind': 'tie', 'name': 'Tie'}, 6: {'kind': 'crescendo', 'name': 'Crescendo'}, 7: {'kind': 'decrescendo', 'name': 'Decrescendo'}, 8: {'kind': 'stems_up', 'name': 'Stems Up'}, 9: {'kind': 'stems_down', 'name': 'Stems Down'}, 10: {'kind': 'octave_shift', 'name': '8va8vb'}, 11: {'kind': 'double_octave_shift', 'name': '15ma15mb'}, 12: {'kind': 'ending', 'name': 'Ending'}, 13: {'kind': 'invisible_rest', 'name': 'Invisify Rests'}, 14: {'kind': 'second_slur', 'name': 'Second Slur'}, 15: {'kind': 'grace_note', 'name': 'Grace Note'}, 19: {'kind': 'trill', 'name': 'Trill'}, 20: {'kind': 'glissando', 'name': 'Glissando'}}
sm_GROUPING_BASES = {81: {'variant': 'group_a', 'span_role': 'start'}, 102: {'variant': 'group_b', 'span_role': 'stop'}}
sm_BARLINE_ESCAPE_MARKERS = {1: [{'kind': 'double_bar', 'name': 'double bar', 'musicxml_location': 'right', 'bar_style': 'light-light', 'placement': 'previous_right'}], 2: [{'kind': 'repeat_start', 'name': 'start repeat', 'musicxml_location': 'left', 'bar_style': 'heavy-light', 'repeat_direction': 'forward'}], 3: [{'kind': 'repeat_end', 'name': 'end repeat', 'musicxml_location': 'right', 'bar_style': 'light-heavy', 'repeat_direction': 'backward', 'placement': 'previous_right'}], 6: [{'kind': 'heavy_heavy_bar', 'name': 'heavy-heavy barline', 'musicxml_location': 'right', 'bar_style': 'heavy-heavy', 'placement': 'previous_right'}], 7: [{'kind': 'heavy_light_bar', 'name': 'heavy-light barline', 'musicxml_location': 'left', 'bar_style': 'heavy-light'}], 8: [{'kind': 'final_barline', 'name': 'final barline', 'musicxml_location': 'right', 'bar_style': 'light-heavy', 'placement': 'previous_right'}], 9: [{'kind': 'repeat_end', 'name': 'end repeat in double repeat', 'musicxml_location': 'right', 'bar_style': 'light-heavy', 'repeat_direction': 'backward', 'placement': 'previous_right', 'compound_barline': 'repeat_end_start'}, {'kind': 'repeat_start', 'name': 'start repeat in double repeat', 'musicxml_location': 'left', 'bar_style': 'heavy-light', 'repeat_direction': 'forward', 'compound_barline': 'repeat_end_start'}]}
sm_CHORD_SYMBOL_BYTES = {9: '\t', 32: ' ', 140: 'A', 141: 'C', 163: '3', 164: '6', 166: '7', 167: '#', 169: 'G', 171: 'E', 172: 'sus', 173: '+', 176: '5', 181: 'm', 182: 'D', 183: 'mi', 186: 'B', 187: '9', 193: '1', 195: 'b', 196: 'F', 207: 'ma', 208: '-', 214: '/'}
sm_ASCII_SIDE_TEXT_BYTES = {9, 10, 13, *range(32, 127)}
sm_DYNAMIC_TEXTS = {'pppp', 'ppp', 'pp', 'p', 'mp', 'mf', 'f', 'ff', 'fff', 'ffff', 'sf', 'sfz', 'sffz', 'fp', 'fz', 'rf', 'rfz', 'sfp', 'sfpp'}
sm_MUSICFONT_DYNAMIC_SYMBOLS = {156: 'f', 157: 'ff', 158: 'fff', 159: 'mf', 160: 'mp', 161: 'p', 162: 'pp', 163: 'ppp', 164: 'fp', 165: 'sfz'}
sm_MUSICFONT_NOTEHEAD_SYMBOLS = {213: {'notehead': 'diamond'}, 216: {'notehead': 'slash', 'stem': 'none'}, 217: {'notehead': 'slash', 'stem': 'down', 'pitch_mode': 'pitched'}}
sm_MUSICFONT_REST_POSITION_SYMBOLS = {124: {}}
sm_MUSICFONT_MEASURE_REPEAT_SYMBOLS = {218: {'measures': 1}}
sm_REHEARSAL_MARK_RE = re.compile('^(?:[A-Z][A-Z0-9]?|[0-9]+)$')
sm_CHORD_TOKEN_RE = re.compile('^[A-G](?:b|#)?(?:(?:ma|maj|mi|min|m|dim|aug|sus|add)?[0-9+\\-#b]*(?:sus[0-9+\\-#b]*)?)?(?:/[A-G](?:b|#)?[0-9+\\-#b]*)?$')
sm_CHORD_SCAN_RE = re.compile('[A-G](?:b|#)?(?:(?:ma|maj|mi|min|m|dim|aug|sus|add)[0-9+\\-#b]*|[0-9][0-9+\\-#b]*(?:sus[0-9+\\-#b]*)?|[-+][0-9+\\-#b]*)?(?:/[A-G](?:b|#)?[0-9+\\-#b]*)?')
sm_NOTE_SYMBOL_NOTATIONS = {174: {'kind': 'articulation', 'element': 'tenuto', 'name': 'tenuto', 'placement': 'below'}, 168: {'kind': 'articulation', 'element': 'accent', 'name': 'accent', 'placement': 'below'}, 175: {'kind': 'articulation', 'element': 'strong-accent', 'name': 'marcato', 'placement': 'below'}, 176: {'kind': 'articulation', 'element': 'staccato', 'name': 'staccato', 'placement': 'below'}, 177: {'kind': 'articulation', 'element': 'staccatissimo', 'name': 'staccatissimo', 'placement': 'below'}, 204: {'kind': 'fermata', 'element': 'fermata', 'name': 'fermata', 'placement': 'above'}, 205: {'kind': 'articulation', 'element': 'caesura', 'name': 'caesura', 'placement': 'above'}, 183: {'kind': 'articulation', 'element': 'breath-mark', 'name': 'breath mark', 'placement': 'above'}, 181: {'kind': 'technical', 'element': 'up-bow', 'name': 'up bow', 'placement': 'below'}, 182: {'kind': 'technical', 'element': 'down-bow', 'name': 'down bow', 'placement': 'below'}, 190: {'kind': 'articulation', 'element': 'stress', 'name': 'stress', 'placement': 'below'}, 191: {'kind': 'articulation', 'element': 'unstress', 'name': 'unstress', 'placement': 'below'}, 192: {'kind': 'technical', 'element': 'open-string', 'name': 'open string', 'placement': 'below'}, 193: {'kind': 'technical', 'element': 'stopped', 'name': 'stopped', 'placement': 'below'}}

def sm_grouping_symbol_info(value: int) -> dict | None:
    """Decode 0016 grouping bytes written as base + menu item.

    The start/stop roles are confirmed for Beam and Tie by Carol's New Ballad.
    The same two-base scheme is used by the app's grouping inserter for other
    span-like marks, so we preserve the role with the raw variant for auditing.
    """
    for base, base_info in sm_GROUPING_BASES.items():
        item_number = value - base
        item = sm_GROUPING_MENU_ITEMS.get(item_number)
        if item is None:
            continue
        return {'menu_item': item_number, 'kind': item['kind'], 'name': item['name'], 'variant': base_info['variant'], 'span_role': base_info['span_role']}
    return None

def sm_note_symbol_notation_info(value: int) -> dict | None:
    notation = sm_NOTE_SYMBOL_NOTATIONS.get(value)
    if notation is None:
        return None
    return {**notation}

def sm_dotted_ticks(base_ticks: int, dots: int) -> int:
    total = base_ticks
    add = base_ticks
    for _ in range(dots):
        add //= 2
        total += add
    return total

def sm_scaled_ticks(base_ticks: int, numerator: int, denominator: int) -> int:
    if denominator <= 0:
        return base_ticks
    return base_ticks * numerator // denominator

def sm_tuple_digit_value(value: int) -> int | None:
    digit = value - 137
    if 0 <= digit <= 9:
        return digit
    return None

def sm_has_grouping_role(symbols: list[dict], kind: str, role: str) -> bool:
    for symbol in symbols:
        grouping = symbol.get('grouping')
        if grouping and grouping.get('kind') == kind and (grouping.get('span_role') == role):
            return True
    return False

def sm_clone_time_modification(time_modification: dict) -> dict:
    clone = dict(time_modification)
    if 'duration_ratio' in clone:
        clone['duration_ratio'] = dict(clone['duration_ratio'])
    if 'encoded_parameter_hex' in clone:
        clone['encoded_parameter_hex'] = list(clone['encoded_parameter_hex'])
    return clone

def sm_triplet_time_modification(symbol: dict) -> dict:
    return {'kind': 'triplet', 'actual_notes': 3, 'normal_notes': 2, 'duration_ratio': {'numerator': 2, 'denominator': 3}, 'start_symbol_hex': symbol['hex'], 'start_offset': symbol['offset']}

def sm_variable_tuplet_time_modification(raw_symbols: list[dict], event_symbols: list[dict]) -> dict | None:
    for index, symbol in enumerate(event_symbols):
        if not sm_has_grouping_role([symbol], 'tuplet', 'start'):
            continue
        parameters = raw_symbols[index + 1:index + 6]
        if len(parameters) < 5:
            continue
        reference_duration_byte = parameters[0]['value'] - 9
        reference_duration = pm_DURATION_TICKS.get(reference_duration_byte)
        digits = [sm_tuple_digit_value(parameter['value']) for parameter in parameters[1:5]]
        if reference_duration is None or any((digit is None for digit in digits)):
            continue
        normal_notes = digits[0] * 10 + digits[1]
        actual_notes = digits[2] * 10 + digits[3]
        if normal_notes <= 0 or actual_notes <= 0:
            continue
        reference_name, reference_ticks = reference_duration
        return {'kind': 'tuplet', 'actual_notes': actual_notes, 'normal_notes': normal_notes, 'duration_ratio': {'numerator': normal_notes, 'denominator': actual_notes}, 'reference_duration_byte': f'{reference_duration_byte:02x}', 'reference_duration_name': reference_name, 'reference_duration_ticks': reference_ticks, 'encoded_parameter_hex': [parameter['hex'] for parameter in parameters], 'start_symbol_hex': symbol['hex'], 'start_offset': symbol['offset']}
    return None

def sm_started_time_modification(raw_symbols: list[dict], event_symbols: list[dict]) -> dict | None:
    for symbol in event_symbols:
        if sm_has_grouping_role([symbol], 'triplet', 'start'):
            return sm_triplet_time_modification(symbol)
    return sm_variable_tuplet_time_modification(raw_symbols, event_symbols)

def sm_has_time_modification_stop(event_symbols: list[dict]) -> bool:
    return sm_has_grouping_role(event_symbols, 'triplet', 'stop') or sm_has_grouping_role(event_symbols, 'tuplet', 'stop')

def sm_time_modified_ticks(base_ticks: int, dots: int, time_modification: dict | None) -> int:
    if time_modification is None:
        return sm_dotted_ticks(base_ticks, dots)
    ratio = time_modification['duration_ratio']
    scaled_base = sm_scaled_ticks(base_ticks, ratio['numerator'], ratio['denominator'])
    return sm_dotted_ticks(scaled_base, dots)

def sm_split_streams(tokens: list[dict]) -> list[list[dict]]:
    streams: list[list[dict]] = [[]]
    for token in tokens:
        if token['class'] == 'stream_separator':
            streams.append([])
        else:
            streams[-1].append(token)
    return streams

def sm_diatonic_pitch_from_position(position: int) -> dict:
    """Map a staff-position byte to a natural pitch using 0x2A == C4.

    Accidentals are separate notation/key-state data, so this deliberately
    returns only the diatonic step and octave.
    """
    delta = position - sm_OBSERVED_MIDDLE_C_POSITION
    octave_delta, step_index = divmod(delta, len(sm_DIATONIC_STEPS))
    return {'step': sm_DIATONIC_STEPS[step_index], 'octave': 4 + octave_delta}

def sm_token_pitch(token: dict) -> dict:
    if token['class'] == 'pitch_or_rest' and token['value'] == 0:
        return {'kind': 'rest'}
    position = token['value']
    pitch = {'kind': 'pitch', 'position_byte': position, 'position_delta_from_observed_middle_c': position - sm_OBSERVED_MIDDLE_C_POSITION, 'diatonic_pitch': sm_diatonic_pitch_from_position(position)}
    if position == sm_OBSERVED_MIDDLE_C_POSITION:
        pitch.update({'observed': 'middle_c', 'musicxml_pitch': {'step': 'C', 'octave': 4}})
    return pitch

def sm_explicit_accidental_from_symbols(symbols: list[dict]) -> dict | None:
    accidental = None
    for symbol in symbols:
        key = symbol['hex'].upper()
        if key in sm_ACCIDENTAL_SYMBOLS:
            accidental = {**sm_ACCIDENTAL_SYMBOLS[key], 'symbol_hex': symbol['hex'], 'offset': symbol['offset']}
    return accidental

def sm_rest_position_symbol_from_symbols(symbols: list[dict]) -> dict | None:
    for symbol in symbols[::-1]:
        rest_symbol = sm_MUSICFONT_REST_POSITION_SYMBOLS.get(symbol['value'])
        if rest_symbol is not None:
            return {**rest_symbol, 'symbol_hex': symbol['hex'], 'offset': symbol['offset']}
    return None

def sm_event_symbol_from_token(symbol: dict) -> dict:
    event_symbol = {'offset': symbol['offset'], 'value': symbol['value'], 'hex': symbol['hex'], 'class': symbol['class'], **({'name': symbol['name']} if 'name' in symbol else {}), **({'pitch_reference_position': symbol['pitch_reference_position'], 'draw_reference_position': symbol['draw_reference_position']} if symbol['class'] == 'clef_symbol' else {})}
    grouping = sm_grouping_symbol_info(symbol['value'])
    if grouping is not None:
        event_symbol['grouping'] = grouping
    notation = sm_note_symbol_notation_info(symbol['value'])
    if notation is not None:
        event_symbol['musicxml_notation'] = notation
    dynamic = sm_MUSICFONT_DYNAMIC_SYMBOLS.get(symbol['value'])
    if dynamic is not None:
        event_symbol['musicxml_dynamic'] = {'text': dynamic, 'symbol_hex': symbol['hex']}
    notehead = sm_MUSICFONT_NOTEHEAD_SYMBOLS.get(symbol['value'])
    if notehead is not None:
        event_symbol['musicxml_notehead'] = {**notehead, 'symbol_hex': symbol['hex']}
    rest_position = sm_MUSICFONT_REST_POSITION_SYMBOLS.get(symbol['value'])
    if rest_position is not None:
        event_symbol['musicxml_rest_position'] = {**rest_position, 'symbol_hex': symbol['hex']}
    return event_symbol

def sm_barline_markers_from_tokens(tokens: list[dict]) -> list[dict]:
    markers = []
    seen_keys = set()
    seen_duration_in_stream = False
    for index, token in enumerate(tokens[:-1]):
        if token['class'] == 'stream_separator':
            seen_duration_in_stream = False
            continue
        if token['class'] == 'duration':
            seen_duration_in_stream = True
            continue
        if token['value'] != 126:
            continue
        if seen_duration_in_stream:
            continue
        argument = tokens[index + 1]
        marker_templates = sm_BARLINE_ESCAPE_MARKERS.get(argument['value'])
        if marker_templates is None:
            continue
        for marker in marker_templates:
            marker_key = (marker['kind'], marker['musicxml_location'], marker.get('placement'), marker.get('compound_barline'))
            if marker_key in seen_keys:
                continue
            seen_keys.add(marker_key)
            markers.append({**marker, 'escape_offset': token['offset'], 'argument_offset': argument['offset'], 'argument_hex': argument['hex']})
    return markers

def sm_clef_symbols_from_tokens(tokens: list[dict]) -> list[dict]:
    clefs = []
    for token in tokens:
        if token['class'] != 'clef_symbol':
            continue
        clefs.append({'index': token['index'], 'offset': token['offset'], 'hex': token['hex'], 'name': token['name'], 'pitch_reference_position': token['pitch_reference_position'], 'draw_reference_position': token['draw_reference_position'], 'candidate_name': token.get('candidate_name'), 'candidate_musicxml_clef': token.get('candidate_musicxml_clef')})
    return clefs

def sm_measure_repeat_from_tokens(tokens: list[dict]) -> dict | None:
    for token in tokens:
        repeat = sm_MUSICFONT_MEASURE_REPEAT_SYMBOLS.get(token['value'])
        if repeat is None:
            continue
        return {**repeat, 'symbol_hex': token['hex'], 'offset': token['offset']}
    return None

def sm_layout_break_from_tokens(tokens: list[dict], events: list[dict]) -> dict | None:
    """Decode manual layout breaks saved in a staff stream.

    The markers are only meaningful on streams that contain real timed events.
    O Holy Night drums has marker-only repeat streams at bar 12; treating those
    as layout breaks would incorrectly force the merged drum staff to follow the
    top staff's break.
    """
    if not events:
        return None
    marker_tokens = [token for token in tokens if token['class'] == 'small_symbol_group' and token['value'] in {147, 148}]
    if not marker_tokens:
        return None
    return {'new_page': any((token['value'] == 147 for token in marker_tokens)), 'new_system': any((token['value'] == 148 for token in marker_tokens)), 'applies': 'after_measure', 'source_hex': [token['hex'] for token in marker_tokens], 'source_offsets': [token['offset'] for token in marker_tokens]}

def sm_decode_chord_symbol_payload(payload: bytes, *, record_kind_byte: int | None=None, tag_byte: int | None=None) -> list[str]:
    parts = []
    saw_chord_font_byte = False
    for value in payload:
        text = sm_CHORD_SYMBOL_BYTES.get(value)
        if text is not None:
            if value not in sm_ASCII_SIDE_TEXT_BYTES:
                saw_chord_font_byte = True
            parts.append(text)
        elif value in sm_ASCII_SIDE_TEXT_BYTES:
            parts.append(chr(value))
        else:
            return []
    return sm_split_chord_symbol_text(''.join(parts), record_kind_byte=record_kind_byte, tag_byte=tag_byte, allow_bare_root=saw_chord_font_byte)

def sm_split_chord_token_items(text: str, *, allow_bare_root: bool=False) -> list[str] | None:
    if sm_is_chord_token(text, allow_bare_root=allow_bare_root):
        return [text]
    compact_chords = sm_split_compact_chord_token(text, allow_bare_root=allow_bare_root)
    if compact_chords:
        return compact_chords
    return None

def sm_decode_chord_symbol_payload_items(payload: bytes, *, record_kind_byte: int | None=None, tag_byte: int | None=None) -> list[dict]:
    """Decode chord-font text while preserving tab-driven note attachment.

    Professional Composer's chord entry field uses tabs as a note cursor:
    each tab advances to the next note/rest event in the current measure, and
    multiple tabs skip events. Chord text itself does not move the cursor; a
    first token with no leading tab still attaches to note 0, and the next tab
    sequence starts from that same pre-first-note cursor. Spaces separate
    visible chord tokens without moving that cursor. Older exporter logic
    normalized whitespace, which lost this attachment data and made later chord
    symbols attach too early.
    """
    raw_tokens: list[dict] = []
    token_parts: list[str] = []
    token_note_index = 0
    note_index = -1
    tabs_since_previous = 0
    saw_chord_font_byte = False

    def flush_token() -> None:
        nonlocal tabs_since_previous, token_parts
        if not token_parts:
            return
        raw_tokens.append({'text': ''.join(token_parts), 'note_index': token_note_index, 'tabs_since_previous': tabs_since_previous})
        token_parts = []
        tabs_since_previous = 0
    for value in payload:
        text = sm_CHORD_SYMBOL_BYTES.get(value)
        if text is not None:
            if value not in sm_ASCII_SIDE_TEXT_BYTES:
                saw_chord_font_byte = True
        elif value in sm_ASCII_SIDE_TEXT_BYTES:
            text = chr(value)
        else:
            return []
        if text == '\t':
            flush_token()
            note_index += 1
            tabs_since_previous += 1
            continue
        if text.isspace():
            flush_token()
            continue
        if not token_parts:
            token_note_index = max(note_index, 0)
        token_parts.append(text)
    flush_token()
    if not raw_tokens:
        return []
    allow_bare_root = saw_chord_font_byte or record_kind_byte == 255 or tag_byte == 56
    chord_items: list[dict] = []
    for raw_token in raw_tokens:
        chords = sm_split_chord_token_items(raw_token['text'], allow_bare_root=allow_bare_root)
        if not chords:
            return []
        for chord in chords:
            chord_items.append({'text': chord, 'tab_note_index': raw_token['note_index'], 'tabs_since_previous': raw_token['tabs_since_previous']})
    if record_kind_byte == 3 and all((not sm_chord_token_has_quality(item['text']) for item in chord_items)):
        return []
    for token_index, item in enumerate(chord_items):
        item['token_index'] = token_index
        item['record_chord_count'] = len(chord_items)
        item['tab_attachment_model'] = 'note_cursor'
    return chord_items

def sm_decode_ascii_side_text(payload: bytes) -> str | None:
    if not payload or any((value not in sm_ASCII_SIDE_TEXT_BYTES for value in payload)):
        return None
    text = payload.decode('mac_roman')
    if not text.strip():
        return None
    return text

def sm_decode_musicfont_slash_fill_payload(payload: bytes) -> str | None:
    """Decode side text made only of tabs/spaces plus Musicfont slash glyphs."""
    slash_count = sum((1 for value in payload if value == 214))
    if slash_count == 0:
        return None
    allowed = {9, 32, 214}
    if any((value not in allowed for value in payload)):
        return None
    return ' '.join(('/' for _ in range(slash_count)))

def sm_normalize_side_text(text: str) -> str:
    return re.sub('\\s+', ' ', text).strip()

def sm_chord_token_has_quality(text: str) -> bool:
    step, _separator, suffix = text.partition('/')
    if not step:
        return False
    root_length = 1
    if len(step) > 1 and step[1] in 'b#':
        root_length = 2
    return len(step) > root_length or bool(suffix)

def sm_is_chord_token(text: str, *, allow_bare_root: bool=False) -> bool:
    if not sm_CHORD_TOKEN_RE.fullmatch(text):
        return False
    return allow_bare_root or sm_chord_token_has_quality(text)

def sm_split_compact_chord_token(text: str, *, allow_bare_root: bool=False) -> list[str]:
    matches = list(sm_CHORD_SCAN_RE.finditer(text))
    if not matches:
        return []
    if ''.join((match.group(0) for match in matches)) != text:
        return []
    chords = [match.group(0) for match in matches]
    if len(chords) == 1 and (not sm_is_chord_token(chords[0], allow_bare_root=allow_bare_root)):
        return []
    if not allow_bare_root and any((not sm_chord_token_has_quality(chord) for chord in chords)):
        return []
    return chords

def sm_split_chord_symbol_text(text: str, *, record_kind_byte: int | None=None, tag_byte: int | None=None, allow_bare_root: bool=False) -> list[str]:
    text = sm_normalize_side_text(text)
    if not text:
        return []
    allow_bare_root = allow_bare_root or record_kind_byte == 255 or tag_byte == 56
    chords: list[str] = []
    for token in text.split():
        if sm_is_chord_token(token, allow_bare_root=allow_bare_root):
            chords.append(token)
            continue
        compact_chords = sm_split_compact_chord_token(token, allow_bare_root=allow_bare_root)
        if compact_chords:
            chords.extend(compact_chords)
            continue
        return []
    if record_kind_byte == 3 and all((not sm_chord_token_has_quality(chord) for chord in chords)):
        return []
    return chords

def sm_side_text_kind(record: dict, text: str) -> str:
    if record.get('record_kind_byte') == 3 and sm_REHEARSAL_MARK_RE.fullmatch(text):
        return 'rehearsal'
    if text.lower() in sm_DYNAMIC_TEXTS:
        return 'dynamic'
    return 'words'

def sm_chord_symbols_from_side_records(records: list[dict]) -> list[dict]:
    chords = []
    for record in records:
        try:
            payload = bytes.fromhex(record['payload_hex'])
        except ValueError:
            continue
        items = sm_decode_chord_symbol_payload_items(payload, record_kind_byte=record.get('record_kind_byte'), tag_byte=record.get('tag_byte'))
        if not items:
            ascii_text = sm_decode_ascii_side_text(payload)
            if ascii_text is not None:
                items = sm_decode_chord_symbol_payload_items(ascii_text.encode('mac_roman'), record_kind_byte=record.get('record_kind_byte'), tag_byte=record.get('tag_byte'))
        for item in items:
            chords.append({'text': item['text'], 'record_index': record['index'], 'scope_or_staff_byte': record.get('scope_or_staff_byte'), 'record_kind_byte': record['record_kind_byte'], 'tag_byte': record.get('tag_byte'), 'aux_byte': record.get('aux_byte'), 'payload_offset': record['payload_offset'], 'payload_hex': record['payload_hex'], 'bounding_rect': record['bounding_rect'], 'tab_note_index': item['tab_note_index'], 'tabs_since_previous': item['tabs_since_previous'], 'token_index': item['token_index'], 'record_chord_count': item['record_chord_count'], 'tab_attachment_model': item['tab_attachment_model']})
    return chords

def sm_side_text_records_from_side_records(records: list[dict]) -> list[dict]:
    side_text_records = []
    for record in records:
        try:
            payload = bytes.fromhex(record['payload_hex'])
        except ValueError:
            continue
        slash_fill_text = sm_decode_musicfont_slash_fill_payload(payload)
        if slash_fill_text is not None:
            side_text_records.append({'kind': 'slash_fill', 'text': slash_fill_text, 'raw_text': payload.decode('mac_roman', errors='replace'), 'record_index': record['index'], 'scope_or_staff_byte': record.get('scope_or_staff_byte'), 'record_kind_byte': record['record_kind_byte'], 'tag_byte': record.get('tag_byte'), 'aux_byte': record.get('aux_byte'), 'payload_offset': record['payload_offset'], 'payload_hex': record['payload_hex'], 'bounding_rect': record['bounding_rect'], 'placement_words_hex': record.get('placement_words_hex'), 'offset_ticks': pm_DURATION_TICKS[131][1]})
            continue
        text = sm_decode_ascii_side_text(payload)
        if text is None:
            continue
        normalized = sm_normalize_side_text(text)
        if sm_split_chord_symbol_text(normalized, record_kind_byte=record.get('record_kind_byte'), tag_byte=record.get('tag_byte')):
            continue
        side_text_records.append({'kind': sm_side_text_kind(record, normalized), 'text': normalized, 'raw_text': text, 'record_index': record['index'], 'scope_or_staff_byte': record.get('scope_or_staff_byte'), 'record_kind_byte': record['record_kind_byte'], 'tag_byte': record.get('tag_byte'), 'aux_byte': record.get('aux_byte'), 'payload_offset': record['payload_offset'], 'payload_hex': record['payload_hex'], 'bounding_rect': record['bounding_rect'], 'placement_words_hex': record.get('placement_words_hex')})
    return side_text_records

def sm_normalize_staff_label(text: str) -> str:
    return re.sub('[^a-z0-9]+', ' ', text.lower()).strip()

def sm_default_clef_for_staff(name: str, abbreviation: str='') -> dict:
    """Fallback for files/streams without decoded packed initial clef state."""
    for label in (sm_normalize_staff_label(name), sm_normalize_staff_label(abbreviation)):
        if not label:
            continue
        words = set(label.split())
        padded = f' {label} '
        if label in sm_BASS_CLEF_EXACT_LABELS:
            return sm_BASS_CLEF.copy()
        if words.intersection(sm_BASS_CLEF_WORDS):
            return sm_BASS_CLEF.copy()
        if any((f' {phrase} ' in padded for phrase in sm_BASS_CLEF_PHRASES)):
            return sm_BASS_CLEF.copy()
    return sm_TREBLE_CLEF.copy()

def sm_initial_state_from_tokens(tokens: list[dict]) -> dict | None:
    if not tokens:
        return None
    return pm_decode_initial_state_byte(tokens[0]['value'])

def sm_staff_metadata(parsed: dict) -> list[dict]:
    staffs = []
    records = parsed.get('staff_records', [])
    layout_map = parsed.get('staff_layout_map', [])
    byte_values = parsed.get('staff_byte_array_values', [])
    for index in range(parsed['staff_count']):
        record = records[index] if index < len(records) else {}
        primary = record.get('primary', {})
        merged = record.get('merged', {})
        name = primary.get('name') or f'Staff {index + 1}'
        abbreviation = primary.get('abbreviation') or ''
        staff = {'index': index, 'number': index + 1, 'name': name, 'layout_map_value': layout_map[index] if index < len(layout_map) else None, 'staff_byte_value': byte_values[index] if index < len(byte_values) else None, 'default_clef': sm_default_clef_for_staff(name, abbreviation)}
        if abbreviation:
            staff['abbreviation'] = abbreviation
        if primary:
            staff['primary_offset'] = primary.get('offset')
            staff['primary_raw_prefix_hex'] = primary.get('raw_prefix_hex')
            staff['primary_raw_tail_hex'] = primary.get('raw_tail_hex')
            staff['primary_tail_fields'] = primary.get('tail_fields')
            transpose = primary.get('tail_fields', {}).get('musicxml_transpose')
            if transpose is not None:
                staff['instrument_transpose'] = transpose
        if merged:
            staff['merged_name'] = merged.get('name', '')
            staff['merged_abbreviation'] = merged.get('abbreviation', '')
            staff['merged_raw_prefix_hex'] = merged.get('raw_prefix_hex')
            staff['merged_raw_tail_hex'] = merged.get('raw_tail_hex')
            staff['merged_tail_fields'] = merged.get('tail_fields')
        staffs.append(staff)
    return staffs

def sm_apply_initial_stream_state(staffs: list[dict], blocks: list[dict]) -> None:
    if not blocks:
        return
    streams = blocks[0].get('streams', [])
    for index, staff in enumerate(staffs):
        if index >= len(streams):
            continue
        initial_state = streams[index].get('initial_state')
        if not initial_state:
            continue
        clef_selector = initial_state.get('clef_selector')
        if clef_selector and clef_selector.get('candidate_musicxml_clef'):
            staff['initial_state_byte'] = initial_state['raw_hex']
            staff['initial_clef_selector'] = clef_selector
            staff['default_clef'] = clef_selector['candidate_musicxml_clef'].copy()

def sm_parse_stream_events(tokens: list[dict]) -> list[dict]:
    events = []
    pending_duration: dict | None = None
    pending_symbols: list[dict] = []
    pending_dots = 0
    active_time_modification: dict | None = None
    active_invisible_rest = False
    index = 0
    while index < len(tokens):
        token = tokens[index]
        class_name = token['class']
        if class_name == 'duration':
            pending_duration = token
            pending_symbols = []
            pending_dots = 0
            index += 1
            continue
        if pending_duration and class_name == 'escape_prefix':
            pending_symbols.append(token)
            if index + 1 < len(tokens):
                pending_symbols.append(tokens[index + 1])
                index += 2
            else:
                index += 1
            continue
        if class_name == 'duration_modifier':
            if token.get('name') == 'augmentation_dot':
                pending_dots = max(pending_dots, 1)
            elif token.get('name') == 'double_augmentation_dot':
                pending_dots = max(pending_dots, 2)
            else:
                pending_symbols.append(token)
            index += 1
            continue
        if pending_duration and class_name in {'pitch_or_position', 'pitch_or_rest'}:
            base_ticks = pending_duration['ticks']
            event_symbols = [sm_event_symbol_from_token(symbol) for symbol in pending_symbols]
            start_time_modification = sm_started_time_modification(pending_symbols, event_symbols)
            if start_time_modification is not None:
                active_time_modification = start_time_modification
            elif active_time_modification is None and sm_has_grouping_role(event_symbols, 'triplet', 'stop'):
                active_time_modification = sm_triplet_time_modification(next((symbol for symbol in event_symbols if sm_has_grouping_role([symbol], 'triplet', 'stop'))))
            if sm_has_grouping_role(event_symbols, 'invisible_rest', 'start'):
                active_invisible_rest = True
            elif not active_invisible_rest and sm_has_grouping_role(event_symbols, 'invisible_rest', 'stop'):
                active_invisible_rest = True
            event_time_modification = sm_clone_time_modification(active_time_modification) if active_time_modification is not None else None
            forced_rest = sm_rest_position_symbol_from_symbols(pending_symbols)
            pitch = {'kind': 'rest'} if forced_rest is not None else sm_token_pitch(token)
            event = {'kind': pitch['kind'], 'offset': pending_duration['offset'], 'duration_byte': pending_duration['hex'], 'duration_name': pending_duration['name'], 'base_ticks': base_ticks, 'dots': pending_dots, 'effective_ticks': sm_time_modified_ticks(base_ticks, pending_dots, event_time_modification), 'source_token_offsets': [pending_duration['offset'], token['offset']]}
            if event_time_modification is not None:
                event['time_modification'] = event_time_modification
            if pitch['kind'] == 'rest' and active_invisible_rest:
                event['invisible_rest'] = True
            if pitch['kind'] == 'rest' and forced_rest is not None:
                event['rest_position'] = {**forced_rest, 'position_byte': token['value'], 'position_hex': token['hex']}
            if pitch['kind'] == 'pitch':
                event['pitch'] = pitch
                accidental = sm_explicit_accidental_from_symbols(pending_symbols)
                if accidental is not None:
                    event['explicit_accidental'] = accidental
            if pending_symbols:
                event['symbols'] = event_symbols
            events.append(event)
            if sm_has_time_modification_stop(event_symbols):
                active_time_modification = None
            if sm_has_grouping_role(event_symbols, 'invisible_rest', 'stop'):
                active_invisible_rest = False
            pending_duration = None
            pending_symbols = []
            pending_dots = 0
            index += 1
            continue
        if pending_duration:
            pending_symbols.append(token)
        index += 1
    return events

def sm_build_score_model(path: Path) -> dict:
    parsed = pm_parse_musi(path)
    blocks = []
    for block in parsed['event_blocks']:
        streams = []
        for stream_index, stream_tokens in enumerate(sm_split_streams(block['tokens'])):
            initial_state = sm_initial_state_from_tokens(stream_tokens)
            events = sm_parse_stream_events(stream_tokens)
            stream = {'index': stream_index, 'token_count': len(stream_tokens), **({'initial_state': initial_state} if initial_state else {}), **({'clef_symbols': clef_symbols} if (clef_symbols := sm_clef_symbols_from_tokens(stream_tokens)) else {}), **({'measure_repeat': measure_repeat} if (measure_repeat := sm_measure_repeat_from_tokens(stream_tokens)) else {}), **({'layout_break': layout_break} if (layout_break := sm_layout_break_from_tokens(stream_tokens, events)) else {}), 'events': events}
            streams.append(stream)
        side_records = block.get('side_payload_records', [])
        chord_symbols = sm_chord_symbols_from_side_records(side_records)
        side_text_records = sm_side_text_records_from_side_records(side_records)
        barline_markers = sm_barline_markers_from_tokens(block['tokens'])
        blocks.append({'index': block['index'], 'offset': block['offset'], 'length_a': block['length_a'], 'length_b': block['length_b'], **({'key_signature': block['key_signature']} if 'key_signature' in block else {}), **({'time_signature': block['time_signature']} if 'time_signature' in block else {}), **({'clef_selector': block['clef_selector']} if 'clef_selector' in block else {}), **({'side_payload_records': side_records} if side_records else {}), **({'chord_symbols': chord_symbols} if chord_symbols else {}), **({'side_text_records': side_text_records} if side_text_records else {}), **({'barline_markers': barline_markers} if barline_markers else {}), **({'side_payload_trailing_hex': block['side_payload_trailing_hex']} if block.get('side_payload_trailing_hex') else {}), 'streams': streams})
    staffs = sm_staff_metadata(parsed)
    sm_apply_initial_stream_state(staffs, blocks)
    return {'path': str(path), 'format_version': parsed['format_version'], 'staff_count': parsed['staff_count'], 'document_text': parsed.get('document_text', {}), **({'metronome_marking': parsed['metronome_marking']} if parsed.get('metronome_marking', {}).get('nonempty') else {}), 'staffs': staffs, 'staff_layout_map': parsed['staff_layout_map'], 'staff_byte_array_values': parsed['staff_byte_array_values'], 'ticks_per_quarter': pm_DURATION_TICKS[131][1], 'event_stream_offset': parsed['event_stream_offset'], 'blocks': blocks}

# MusicXML writer
TYPE_NAMES = {'double_whole': 'breve', 'whole': 'whole', 'half': 'half', 'quarter': 'quarter', 'eighth': 'eighth', 'sixteenth': '16th', 'thirty_second': '32nd', 'sixty_fourth': '64th', 'one_twenty_eighth': '128th'}
BEAM_LEVELS = {'eighth': 1, 'sixteenth': 2, 'thirty_second': 3, 'sixty_fourth': 4, 'one_twenty_eighth': 5}
SHARP_ORDER = ['F', 'C', 'G', 'D', 'A', 'E', 'B']
FLAT_ORDER = ['B', 'E', 'A', 'D', 'G', 'C', 'F']
DIATONIC_STEPS = ['C', 'D', 'E', 'F', 'G', 'A', 'B']
STEP_INDEX = {step: index for index, step in enumerate(DIATONIC_STEPS)}
STEP_SEMITONES = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}
NATURAL_FIFTHS = {'C': 0, 'D': 2, 'E': 4, 'F': -1, 'G': 1, 'A': 3, 'B': 5}
CHORD_KIND_VALUES = {'': ('major', ''), 'm': ('minor', 'm'), 'mi': ('minor', 'mi'), 'min': ('minor', 'min'), '6': ('major-sixth', '6'), 'm6': ('minor-sixth', 'm6'), 'mi6': ('minor-sixth', 'mi6'), 'min6': ('minor-sixth', 'min6'), 'm7': ('minor-seventh', 'm7'), 'mi7': ('minor-seventh', 'mi7'), 'min7': ('minor-seventh', 'min7'), 'm9': ('minor-ninth', 'm9'), 'mi9': ('minor-ninth', 'mi9'), 'min9': ('minor-ninth', 'min9'), 'ma7': ('major-seventh', 'ma7'), 'maj7': ('major-seventh', 'maj7'), '7': ('dominant', '7'), '9': ('dominant-ninth', '9'), '11': ('dominant-11th', '11'), '13': ('dominant-13th', '13'), 'dim': ('diminished', 'dim'), 'dim7': ('diminished-seventh', 'dim7'), '+': ('augmented', '+'), 'aug': ('augmented', 'aug'), 'sus': ('suspended-fourth', 'sus'), 'sus4': ('suspended-fourth', 'sus4'), 'sus2': ('suspended-second', 'sus2'), 'mi7-5': ('half-diminished', 'mi7-5'), 'mi7b5': ('half-diminished', 'mi7b5'), 'm7-5': ('half-diminished', 'm7-5'), 'm7b5': ('half-diminished', 'm7b5')}
DYNAMIC_ELEMENTS = {'p', 'pp', 'ppp', 'pppp', 'f', 'ff', 'fff', 'ffff', 'mp', 'mf', 'sf', 'sfp', 'sfpp', 'fp', 'rf', 'rfz', 'sfz', 'sffz', 'fz'}
XML_SPACE = '{http://www.w3.org/XML/1998/namespace}space'
NO_ALTER_OVERRIDE = object()
ACCIDENTAL_NAME_BY_ALTER = {-2: 'flat-flat', -1: 'flat', 0: 'natural', 1: 'sharp', 2: 'double-sharp'}

def child(parent: ET.Element, tag: str, text: str | int | None=None) -> ET.Element:
    elem = ET.SubElement(parent, tag)
    if text is not None:
        elem.text = str(text)
    return elem

def indent(elem: ET.Element, level: int=0) -> None:
    pad = '\n' + level * '  '
    if len(elem):
        if not elem.text or not elem.text.strip():
            elem.text = pad + '  '
        for child_elem in elem:
            indent(child_elem, level + 1)
        if not child_elem.tail or not child_elem.tail.strip():
            child_elem.tail = pad
    if level and (not elem.tail or not elem.tail.strip()):
        elem.tail = pad

def add_attributes(measure: ET.Element, divisions: int | None=None, key_fifths: int | None=None, time_signature: dict | None=None, clef_info: dict | None=None, transpose_info: dict | None=None) -> None:
    attrs = child(measure, 'attributes')
    if divisions is not None:
        child(attrs, 'divisions', divisions)
    if key_fifths is not None:
        key = child(attrs, 'key')
        child(key, 'fifths', key_fifths)
    if time_signature is not None:
        time = child(attrs, 'time')
        if 'symbol' in time_signature:
            time.set('symbol', time_signature['symbol'])
        child(time, 'beats', time_signature['beats'])
        child(time, 'beat-type', time_signature['beat_type'])
    if clef_info is not None:
        add_clef(attrs, clef_info)
    if transpose_info is not None:
        add_transpose(attrs, transpose_info)

def add_layout_print(measure: ET.Element, layout_break: dict) -> None:
    print_elem = child(measure, 'print')
    if layout_break.get('new_page'):
        print_elem.set('new-page', 'yes')
    if layout_break.get('new_system') or layout_break.get('new_page'):
        print_elem.set('new-system', 'yes')

def add_measure_repeat_style(measure: ET.Element, repeat: dict | None=None, repeat_type: str='start') -> None:
    attrs = child(measure, 'attributes')
    measure_style = child(attrs, 'measure-style')
    text = '' if repeat_type == 'stop' else (repeat or {}).get('measures', 1)
    measure_repeat = child(measure_style, 'measure-repeat', text)
    measure_repeat.set('type', repeat_type)
    if repeat_type != 'stop':
        measure_repeat.set('slashes', '1')

def add_clef(parent: ET.Element, clef_info: dict) -> None:
    clef = child(parent, 'clef')
    child(clef, 'sign', clef_info['sign'])
    if 'line' in clef_info:
        child(clef, 'line', clef_info['line'])
    if 'octave_change' in clef_info:
        child(clef, 'clef-octave-change', clef_info['octave_change'])

def add_transpose(parent: ET.Element, transpose_info: dict) -> None:
    diatonic = transpose_info.get('diatonic', 0)
    chromatic = transpose_info.get('chromatic', 0)
    if not diatonic and (not chromatic):
        return
    transpose = child(parent, 'transpose')
    child(transpose, 'diatonic', diatonic)
    child(transpose, 'chromatic', chromatic)

def add_pitch(parent: ET.Element, pitch_data: dict) -> None:
    pitch_elem = child(parent, 'pitch')
    child(pitch_elem, 'step', pitch_data['step'])
    if 'alter' in pitch_data:
        child(pitch_elem, 'alter', pitch_data['alter'])
    child(pitch_elem, 'octave', pitch_data['octave'])

def add_unpitched_display(parent: ET.Element, pitch_data: dict) -> None:
    unpitched = child(parent, 'unpitched')
    child(unpitched, 'display-step', pitch_data['step'])
    child(unpitched, 'display-octave', pitch_data['octave'])

def accidental_name_for_pitch(pitch_data: dict) -> str | None:
    return ACCIDENTAL_NAME_BY_ALTER.get(int(pitch_data.get('alter', 0)))

def pitch_diatonic_abs(pitch_data: dict) -> int:
    return int(pitch_data['octave']) * len(DIATONIC_STEPS) + STEP_INDEX[pitch_data['step']]

def pitch_chromatic_abs(pitch_data: dict) -> int:
    return int(pitch_data['octave']) * 12 + STEP_SEMITONES[pitch_data['step']] + int(pitch_data.get('alter', 0))

def pitch_from_abs(diatonic_abs: int, chromatic_abs: int) -> dict:
    octave, step_index = divmod(diatonic_abs, len(DIATONIC_STEPS))
    step = DIATONIC_STEPS[step_index]
    natural_chromatic = octave * 12 + STEP_SEMITONES[step]
    alter = chromatic_abs - natural_chromatic
    pitch = {'step': step, 'octave': octave}
    if alter:
        pitch['alter'] = alter
    return pitch

def staff_line_pitch(clef_info: dict | None, line: int=3) -> dict:
    reference_by_sign = {'G': ('G', 4), 'F': ('F', 3), 'C': ('C', 4)}
    if not clef_info:
        clef_info = {'sign': 'G', 'line': 2}
    sign = clef_info.get('sign')
    reference = reference_by_sign.get(sign)
    if reference is None:
        return {'step': 'B', 'octave': 4}
    reference_step, reference_octave = reference
    reference_line = int(clef_info.get('line', 2 if sign == 'G' else 4))
    diatonic_abs = reference_octave * len(DIATONIC_STEPS) + STEP_INDEX[reference_step] + (line - reference_line) * 2
    octave, step_index = divmod(diatonic_abs, len(DIATONIC_STEPS))
    return {'step': DIATONIC_STEPS[step_index], 'octave': octave}

def written_pitch_for_transposing_part(source_pitch: dict, transpose_info: dict | None) -> dict:
    if not transpose_info:
        return dict(source_pitch)
    diatonic = int(transpose_info.get('diatonic', 0))
    chromatic = int(transpose_info.get('chromatic', 0))
    if not diatonic and (not chromatic):
        return dict(source_pitch)
    return pitch_from_abs(pitch_diatonic_abs(source_pitch) - diatonic, pitch_chromatic_abs(source_pitch) - chromatic)

def written_key_fifths(source_fifths: int, transpose_info: dict | None) -> int:
    if not transpose_info:
        return source_fifths
    step = transpose_info.get('step')
    if step not in NATURAL_FIFTHS:
        return source_fifths
    alter = int(transpose_info.get('alter', 0))
    sounding_fifths_for_written_c = NATURAL_FIFTHS[step] + 7 * alter
    return source_fifths - sounding_fifths_for_written_c

def parse_chord_note(text: str) -> tuple[str, int, str]:
    if not text or text[0] not in 'ABCDEFG':
        return ('C', 0, text)
    step = text[0]
    alter = 0
    index = 1
    if index < len(text) and text[index] == 'b':
        alter = -1
        index += 1
    elif index < len(text) and text[index] == '#':
        alter = 1
        index += 1
    return (step, alter, text[index:])

def add_chord_note(parent: ET.Element, prefix: str, text: str) -> str:
    step, alter, suffix = parse_chord_note(text)
    child(parent, f'{prefix}-step', step)
    if alter:
        child(parent, f'{prefix}-alter', alter)
    return suffix

def normalized_chord_quality(text: str) -> str:
    if text.startswith('maj'):
        return 'ma' + text[3:]
    if text.startswith('min'):
        return 'mi' + text[3:]
    return text

def add_harmony(parent: ET.Element, chord: dict, offset: int | None=None) -> None:
    text = chord['text']
    root_text, separator, bass_text = text.partition('/')
    harmony = child(parent, 'harmony')
    root = child(harmony, 'root')
    quality = normalized_chord_quality(add_chord_note(root, 'root', root_text))
    kind_value, kind_text = CHORD_KIND_VALUES.get(quality, ('other', quality))
    kind = child(harmony, 'kind', kind_value)
    kind.set('text', kind_text)
    if separator:
        bass = child(harmony, 'bass')
        add_chord_note(bass, 'bass', bass_text)
    if offset:
        child(harmony, 'offset', offset)

def add_barline(parent: ET.Element, marker: dict) -> None:
    barline = child(parent, 'barline')
    barline.set('location', marker['musicxml_location'])
    child(barline, 'bar-style', marker['bar_style'])
    if marker.get('ending'):
        ending_info = marker['ending']
        ending = child(barline, 'ending')
        ending.set('number', ending_info['number'])
        ending.set('type', ending_info['type'])
    if marker.get('repeat_direction'):
        repeat = child(barline, 'repeat')
        repeat.set('direction', marker['repeat_direction'])

def ending_barline_marker(location: str, ending_type: str, number: str) -> dict:
    return {'kind': 'ending', 'name': f'ending {ending_type}', 'musicxml_location': location, 'bar_style': 'regular', 'ending': {'number': number, 'type': ending_type}}

def marker_with_ending(marker: dict, ending_type: str, number: str) -> dict:
    return {**marker, 'ending': {'number': number, 'type': ending_type}}

def add_barline_sequence(parent: ET.Element, markers: list[dict], ending_type: str | None=None, ending_number: str | None=None, ending_location: str='right') -> None:
    merged_ending = False
    for marker in markers:
        if ending_type is not None and (not merged_ending):
            add_barline(parent, marker_with_ending(marker, ending_type, ending_number or '1'))
            merged_ending = True
        else:
            add_barline(parent, marker)
    if ending_type is not None and (not merged_ending):
        add_barline(parent, ending_barline_marker(ending_location, ending_type, ending_number or '1'))

def pop_trailing_standalone_ending(parent: ET.Element, ending_type: str) -> str | None:
    children = list(parent)
    if not children:
        return None
    barline = children[-1]
    if barline.tag != 'barline' or barline.get('location') != 'right':
        return None
    ending = barline.find('ending')
    repeat = barline.find('repeat')
    bar_style = barline.find('bar-style')
    if ending is None or ending.get('type') != ending_type or repeat is not None or (bar_style is None) or (bar_style.text != 'regular'):
        return None
    parent.remove(barline)
    return ending.get('number') or '1'

def add_wedge_direction(parent: ET.Element, wedge_type: str) -> None:
    direction = child(parent, 'direction')
    direction_type = child(direction, 'direction-type')
    wedge = child(direction_type, 'wedge')
    wedge.set('type', wedge_type)

def add_dynamic_direction(parent: ET.Element, text: str, *, placement: str='below', offset: int | None=None) -> None:
    text = musicxml_safe_text(text)
    if not text.strip():
        return
    direction = child(parent, 'direction')
    direction.set('placement', placement)
    direction_type = child(direction, 'direction-type')
    dynamics = child(direction_type, 'dynamics')
    dynamic_name = text.lower()
    if dynamic_name in DYNAMIC_ELEMENTS:
        child(dynamics, dynamic_name)
    else:
        child(dynamics, 'other-dynamics', text)
    if offset:
        child(direction, 'offset', offset)

def apply_explicit_accidental(pitch_data: dict, accidental: dict | None) -> dict:
    pitch = dict(pitch_data)
    if accidental is not None:
        pitch['alter'] = accidental['alter']
    return pitch

def apply_alter_override(pitch_data: dict, alter: int) -> dict:
    pitch = dict(pitch_data)
    pitch['alter'] = alter
    return pitch

def apply_key_signature(pitch_data: dict, fifths: int) -> dict:
    pitch = dict(pitch_data)
    step = pitch['step']
    if fifths > 0 and step in SHARP_ORDER[:fifths]:
        pitch['alter'] = 1
    elif fifths < 0 and step in FLAT_ORDER[:abs(fifths)]:
        pitch['alter'] = -1
    return pitch

def apply_measure_accidental_state(pitch_data: dict, accidental: dict | None, active_key_fifths: int, measure_accidental_state: dict[tuple[str, int], int], inherited_tie_alter: int | object=NO_ALTER_OVERRIDE) -> dict:
    pitch_key = (pitch_data['step'], pitch_data['octave'])
    if accidental is not None:
        measure_accidental_state[pitch_key] = accidental['alter']
        return apply_explicit_accidental(pitch_data, accidental)
    if inherited_tie_alter is not NO_ALTER_OVERRIDE:
        return apply_alter_override(pitch_data, inherited_tie_alter)
    if pitch_key in measure_accidental_state:
        pitch = dict(pitch_data)
        alter = measure_accidental_state[pitch_key]
        if alter:
            pitch['alter'] = alter
        return pitch
    return apply_key_signature(pitch_data, active_key_fifths)

def add_position_lyric(note: ET.Element, position: int, delta: int) -> None:
    lyric = child(note, 'lyric')
    child(lyric, 'text', f'PC pos 0x{position:02X} d{delta:+d}')

def grouping_roles(event: dict, kind: str) -> list[str]:
    roles = []
    for symbol in event.get('symbols', []):
        grouping = symbol.get('grouping')
        if grouping and grouping.get('kind') == kind:
            roles.append(grouping['span_role'])
    role_order = {'stop': 0, 'start': 1}
    return sorted(set(roles), key=lambda role: role_order.get(role, 99))

def has_grouping(event: dict, kind: str) -> bool:
    return bool(grouping_roles(event, kind))

def event_tie_key(event: dict) -> tuple[str, int] | None:
    if event['kind'] != 'pitch':
        return None
    pitch = event.get('pitch')
    if not pitch or 'position_byte' not in pitch:
        return None
    return ('position', pitch['position_byte'])

def musicxml_tie_roles(event: dict, active_tie_keys: set[tuple[str, int]]) -> list[str]:
    raw_roles = set(grouping_roles(event, 'tie'))
    tie_key = event_tie_key(event)
    if tie_key is not None and tie_key in active_tie_keys:
        raw_roles.add('stop')
        if 'stop' not in grouping_roles(event, 'tie'):
            raw_roles.add('start')
    role_order = {'stop': 0, 'start': 1}
    return sorted(raw_roles, key=lambda role: role_order.get(role, 99))

def inherited_tie_alter(event: dict, tie_roles: list[str], active_tie_alters: dict[tuple[str, int], int]) -> int | object:
    if event.get('explicit_accidental') is not None or 'stop' not in tie_roles:
        return NO_ALTER_OVERRIDE
    tie_key = event_tie_key(event)
    if tie_key is None or tie_key not in active_tie_alters:
        return NO_ALTER_OVERRIDE
    return active_tie_alters[tie_key]

def update_active_tie_state(event: dict, active_tie_keys: set[tuple[str, int]], active_tie_alters: dict[tuple[str, int], int], tie_pitch: dict | None) -> None:
    tie_key = event_tie_key(event)
    if tie_key is None:
        return
    raw_roles = grouping_roles(event, 'tie')
    if 'stop' in raw_roles:
        active_tie_keys.discard(tie_key)
        active_tie_alters.pop(tie_key, None)
    if 'start' in raw_roles:
        active_tie_keys.add(tie_key)
        if tie_pitch is not None:
            active_tie_alters[tie_key] = tie_pitch.get('alter', 0)

def beam_level_count(event: dict) -> int:
    return BEAM_LEVELS.get(event['duration_name'], 0)

def add_beam_run_roles(beam_roles: dict[int, dict[int, str]], group_indices: list[int], events: list[dict], level: int) -> None:
    run: list[int] = []

    def flush_run() -> None:
        if not run:
            return
        if len(run) == 1:
            index = run[0]
            hook = 'forward hook' if any((beam_level_count(events[later_index]) >= 1 for later_index in group_indices[group_indices.index(index) + 1:])) else 'backward hook'
            beam_roles.setdefault(index, {})[level] = hook
            return
        for run_index, event_index in enumerate(run):
            if run_index == 0:
                value = 'begin'
            elif run_index == len(run) - 1:
                value = 'end'
            else:
                value = 'continue'
            beam_roles.setdefault(event_index, {})[level] = value
    for event_index in group_indices:
        if beam_level_count(events[event_index]) >= level:
            run.append(event_index)
        else:
            flush_run()
            run = []
    flush_run()

def materialize_beam_group(beam_roles: dict[int, dict[int, str]], events: list[dict], start_index: int, stop_index: int) -> None:
    group_indices = [event_index for event_index in range(start_index, stop_index + 1) if beam_level_count(events[event_index]) > 0]
    if len(group_indices) < 2:
        return
    max_level = max((beam_level_count(events[event_index]) for event_index in group_indices))
    for level in range(1, max_level + 1):
        add_beam_run_roles(beam_roles, group_indices, events, level)

def measure_beam_roles(events: list[dict]) -> dict[int, dict[int, str]]:
    beam_roles: dict[int, dict[int, str]] = {}
    active_start: int | None = None
    for index, event in enumerate(events):
        roles = grouping_roles(event, 'beam')
        if 'start' in roles and active_start is None:
            active_start = index
        if 'stop' in roles:
            if active_start is not None:
                materialize_beam_group(beam_roles, events, active_start, index)
                active_start = None
            else:
                levels = beam_level_count(event)
                for level in range(1, levels + 1):
                    beam_roles.setdefault(index, {})[level] = 'end'
    if active_start is not None:
        materialize_beam_group(beam_roles, events, active_start, len(events) - 1)
    return beam_roles

def ending_number_from_event(event: dict) -> str | None:
    symbols = event.get('symbols', [])
    for index, symbol in enumerate(symbols):
        grouping = symbol.get('grouping')
        if not (grouping and grouping.get('kind') == 'ending' and (grouping.get('span_role') == 'start')):
            continue
        digits = []
        for parameter in symbols[index + 1:]:
            digit = sm_tuple_digit_value(parameter['value'])
            if digit is None:
                break
            digits.append(str(digit))
        if digits:
            return ''.join(digits)
    return None

def measure_ending_start_number(events: list[dict]) -> str | None:
    for event in events:
        if 'start' not in grouping_roles(event, 'ending'):
            continue
        return ending_number_from_event(event) or '1'
    return None

def measure_has_ending_stop(events: list[dict]) -> bool:
    return any(('stop' in grouping_roles(event, 'ending') for event in events))

def ensure_notations(note: ET.Element, current: ET.Element | None) -> ET.Element:
    if current is not None:
        return current
    existing = note.find('notations')
    if existing is not None:
        return existing
    return child(note, 'notations')

def add_tie_elements(note: ET.Element, event: dict, roles: list[str]) -> list[str]:
    if event['kind'] != 'pitch':
        return []
    for role in roles:
        tie = child(note, 'tie')
        tie.set('type', role)
    return roles

def add_beam_elements(note: ET.Element, event: dict, beam_roles: dict[int, str] | None=None) -> None:
    if beam_roles is None:
        roles = grouping_roles(event, 'beam')
        if not roles:
            return
        beam_value = {'start': 'begin', 'stop': 'end'}.get(roles[-1])
        levels = beam_level_count(event)
        if beam_value is None or levels <= 0:
            return
        beam_roles = {number: beam_value for number in range(1, levels + 1)}
    for number in sorted(beam_roles):
        beam = child(note, 'beam', beam_roles[number])
        if number > 1:
            beam.set('number', str(number))

def add_time_modification(note: ET.Element, event: dict) -> None:
    time_modification = event.get('time_modification')
    if not time_modification:
        return
    time_mod = child(note, 'time-modification')
    child(time_mod, 'actual-notes', time_modification['actual_notes'])
    child(time_mod, 'normal-notes', time_modification['normal_notes'])

def add_grouping_notations(note: ET.Element, event: dict, tie_roles: list[str]) -> None:
    notations: ET.Element | None = None
    for role in tie_roles:
        notations = ensure_notations(note, notations)
        tied = child(notations, 'tied')
        tied.set('type', role)
    for role in grouping_roles(event, 'slur'):
        notations = ensure_notations(note, notations)
        slur = child(notations, 'slur')
        slur.set('type', role)
        slur.set('number', '1')
    for role in grouping_roles(event, 'second_slur'):
        notations = ensure_notations(note, notations)
        slur = child(notations, 'slur')
        slur.set('type', role)
        slur.set('number', '2')
    for kind, number in (('triplet', '1'), ('tuplet', '1')):
        for role in grouping_roles(event, kind):
            notations = ensure_notations(note, notations)
            tuplet = child(notations, 'tuplet')
            tuplet.set('type', role)
            tuplet.set('number', number)
    for role in grouping_roles(event, 'glissando'):
        notations = ensure_notations(note, notations)
        glissando = child(notations, 'glissando')
        glissando.set('type', role)
        glissando.set('number', '1')
    for role in grouping_roles(event, 'trill'):
        notations = ensure_notations(note, notations)
        ornaments = child(notations, 'ornaments')
        if role == 'start':
            child(ornaments, 'trill-mark')
        wavy_line = child(ornaments, 'wavy-line')
        wavy_line.set('type', role)
        wavy_line.set('number', '1')

def add_note_symbol_notations(note: ET.Element, event: dict) -> None:
    notations: ET.Element | None = None
    articulations: ET.Element | None = None
    technical: ET.Element | None = None
    for symbol in event.get('symbols', []):
        notation = symbol.get('musicxml_notation')
        if not notation:
            continue
        notations = ensure_notations(note, notations)
        kind = notation['kind']
        if kind == 'articulation':
            if articulations is None:
                articulations = child(notations, 'articulations')
            elem = child(articulations, notation['element'])
        elif kind == 'technical':
            if technical is None:
                technical = child(notations, 'technical')
            elem = child(technical, notation['element'])
        elif kind == 'fermata':
            elem = child(notations, 'fermata')
        else:
            continue
        if (placement := notation.get('placement')):
            elem.set('placement', placement)

def musicxml_notehead_info(event: dict) -> dict | None:
    for symbol in event.get('symbols', []):
        notehead = symbol.get('musicxml_notehead')
        if notehead:
            return notehead
    return None

def add_event_directions(parent: ET.Element, event: dict) -> None:
    seen_dynamics = set()
    for symbol in event.get('symbols', []):
        dynamic = symbol.get('musicxml_dynamic')
        if not dynamic:
            continue
        text = dynamic.get('text')
        if not text or text in seen_dynamics:
            continue
        seen_dynamics.add(text)
        add_dynamic_direction(parent, text, offset=event['effective_ticks'] if event['kind'] == 'rest' else None)
    for role in grouping_roles(event, 'crescendo'):
        add_wedge_direction(parent, 'crescendo' if role == 'start' else 'stop')
    for role in grouping_roles(event, 'decrescendo'):
        add_wedge_direction(parent, 'diminuendo' if role == 'start' else 'stop')

def part_metadata(model: dict, staff_index: int) -> dict:
    staffs = model.get('staffs', [])
    if staff_index < len(staffs):
        staff = staffs[staff_index]
        name = (staff.get('name') or f'Staff {staff_index + 1}').rstrip()
        abbreviation = (staff.get('abbreviation') or '').rstrip()
        return {'name': name or f'Staff {staff_index + 1}', 'abbreviation': abbreviation}
    return {'name': f'Staff {staff_index + 1}', 'abbreviation': ''}

def display_part_specs(model: dict) -> list[dict]:
    staff_count = max(1, model['staff_count'])
    layout_map = model.get('staff_layout_map') or []
    groups: dict[tuple[str, int], dict] = {}
    for staff_index in range(staff_count):
        layout_value = layout_map[staff_index] if staff_index < len(layout_map) else staff_index
        if isinstance(layout_value, int) and layout_value >= 0:
            key = ('layout', layout_value)
            sort_key = layout_value
        else:
            key = ('staff', staff_index)
            sort_key = staff_index
        group = groups.setdefault(key, {'layout_index': layout_value, 'sort_key': sort_key, 'staff_indices': []})
        group['staff_indices'].append(staff_index)
    parts = sorted(groups.values(), key=lambda group: (group['sort_key'], group['staff_indices'][0]))
    for part_index, spec in enumerate(parts):
        spec['part_id'] = f'P{part_index + 1}'
        spec['primary_staff_index'] = spec['staff_indices'][0]
        spec['is_merged'] = len(spec['staff_indices']) > 1
    return parts

def display_part_metadata(model: dict, spec: dict) -> dict:
    staff_indices = spec['staff_indices']
    if len(staff_indices) == 1:
        return part_metadata(model, staff_indices[0])
    staffs = model.get('staffs', [])
    for staff_index in staff_indices:
        if staff_index >= len(staffs):
            continue
        staff = staffs[staff_index]
        name = (staff.get('merged_name') or '').rstrip()
        abbreviation = (staff.get('merged_abbreviation') or '').rstrip()
        if name:
            return {'name': name, 'abbreviation': abbreviation}
    first = part_metadata(model, staff_indices[0])
    return {'name': first['name'], 'abbreviation': first.get('abbreviation', '')}

def staff_byte_value(model: dict, staff_index: int) -> int | None:
    staffs = model.get('staffs', [])
    if staff_index >= len(staffs):
        return None
    value = staffs[staff_index].get('staff_byte_value')
    return value if isinstance(value, int) else None

def exported_block_indices(model: dict) -> set[int]:
    indices: set[int] = set()
    for block in model.get('blocks', []):
        if block.get('index') == 0:
            indices.add(block['index'])
            continue
        if block.get('chord_symbols') or block.get('side_text_records') or any((stream.get('events') for stream in block.get('streams', []))) or any((stream.get('measure_repeat') for stream in block.get('streams', []))) or any((stream.get('layout_break') for stream in block.get('streams', []))):
            indices.add(block['index'])
    return indices

def merge_layout_break(target: dict, source: dict) -> None:
    if source.get('new_page'):
        target['new_page'] = True
    if source.get('new_system') or source.get('new_page'):
        target['new_system'] = True

def display_part_print_breaks(model: dict, staff_indices: list[int]) -> dict[int, dict]:
    breaks_by_measure: dict[int, dict] = {}
    blocks = model.get('blocks', [])
    if not blocks:
        return breaks_by_measure
    for block_pos, block in enumerate(blocks):
        combined = {'new_page': False, 'new_system': False}
        for staff_index in staff_indices:
            streams = block.get('streams', [])
            if staff_index >= len(streams):
                continue
            layout_break = streams[staff_index].get('layout_break')
            if layout_break is not None:
                merge_layout_break(combined, layout_break)
        if not combined['new_page'] and (not combined['new_system']):
            continue
        target_pos = min(block_pos + 1, len(blocks) - 1)
        target_index = blocks[target_pos]['index']
        target = breaks_by_measure.setdefault(target_index, {'new_page': False, 'new_system': False})
        merge_layout_break(target, combined)
    return breaks_by_measure

def initial_clef_for_part(model: dict, staff_index: int) -> dict:
    staffs = model.get('staffs', [])
    if staff_index < len(staffs):
        clef = staffs[staff_index].get('default_clef')
        if isinstance(clef, dict) and clef.get('sign'):
            return clef.copy()
    return {'sign': 'G', 'line': 2}

def initial_transpose_for_part(model: dict, staff_index: int) -> dict | None:
    staffs = model.get('staffs', [])
    if staff_index >= len(staffs):
        return None
    transpose = staffs[staff_index].get('instrument_transpose')
    if not isinstance(transpose, dict):
        return None
    if not transpose.get('diatonic') and (not transpose.get('chromatic')):
        return None
    return transpose.copy()

def musicxml_safe_text(text: str) -> str:
    return ''.join((char for char in text if char in '\t\n\r' or ord(char) >= 32))

def title_page_text(document_text: dict, field_name: str) -> str:
    field = document_text.get('title_page', {}).get('fields', {}).get(field_name, {})
    return musicxml_safe_text(field.get('text', ''))

def page_text(document_text: dict, kind: str, field_name: str) -> str:
    field = document_text.get(kind, {}).get('fields', {}).get(field_name, {})
    return musicxml_safe_text(field.get('text', ''))

def add_preserved_text(parent: ET.Element, tag: str, text: str) -> ET.Element:
    elem = child(parent, tag, text)
    if text != text.strip():
        elem.set(XML_SPACE, 'preserve')
    return elem

def add_text_direction(parent: ET.Element, text_record: dict, *, placement: str='above') -> None:
    text = musicxml_safe_text(text_record.get('text', ''))
    if not text.strip():
        return
    direction = child(parent, 'direction')
    direction.set('placement', placement)
    direction_type = child(direction, 'direction-type')
    kind = text_record.get('kind')
    if kind == 'rehearsal':
        add_preserved_text(direction_type, 'rehearsal', text)
    elif kind == 'dynamic':
        dynamics = child(direction_type, 'dynamics')
        dynamic_name = text.lower()
        if dynamic_name in DYNAMIC_ELEMENTS:
            child(dynamics, dynamic_name)
        else:
            child(dynamics, 'other-dynamics', text)
    else:
        words = add_preserved_text(direction_type, 'words', text)
        if kind == 'slash_fill':
            words.set('font-size', '16')
            words.set('relative-y', '-18')
    if text_record.get('offset_ticks'):
        child(direction, 'offset', str(text_record['offset_ticks']))

def add_metronome_direction(parent: ET.Element, marking: dict | None) -> None:
    if not marking or not marking.get('per_minute'):
        return
    beat_unit = marking.get('musicxml_beat_unit') or TYPE_NAMES.get(marking.get('duration_name', ''), 'quarter')
    direction = child(parent, 'direction')
    direction.set('placement', 'above')
    direction_type = child(direction, 'direction-type')
    metronome = child(direction_type, 'metronome')
    child(metronome, 'beat-unit', beat_unit)
    child(metronome, 'per-minute', marking['per_minute'])
    sound = child(direction, 'sound')
    sound.set('tempo', str(marking['per_minute']))

def add_backup(parent: ET.Element, duration: int) -> None:
    if duration <= 0:
        return
    backup = child(parent, 'backup')
    child(backup, 'duration', duration)

def measure_duration_ticks(time_signature: dict, ticks_per_quarter: int) -> int:
    beats = int(time_signature.get('beats', 4) or 4)
    beat_type = int(time_signature.get('beat_type', 4) or 4)
    if beat_type <= 0:
        beat_type = 4
    return beats * ticks_per_quarter * 4 // beat_type

def event_start_ticks(events: list[dict], *, pitch_only: bool=False) -> list[int]:
    starts = []
    ticks = 0
    for event in events:
        if not pitch_only or event.get('kind') == 'pitch':
            starts.append(ticks)
        ticks += event['effective_ticks']
    return starts

def events_for_chord_symbol(chord_symbol: dict, voice_payloads: list[dict], primary_events: list[dict]) -> list[dict]:
    scope = chord_symbol.get('scope_or_staff_byte')
    if isinstance(scope, int):
        for payload in voice_payloads:
            if payload['staff_index'] == scope and payload['events']:
                return payload['events']
    if primary_events:
        return primary_events
    for payload in voice_payloads:
        if payload['events']:
            return payload['events']
    return []

def note_cursor_harmony_offset(chord_symbol: dict, events: list[dict]) -> int | None:
    note_index = chord_symbol.get('tab_note_index')
    if not isinstance(note_index, int):
        return None
    starts = event_start_ticks(events)
    if not starts:
        return None
    start = starts[min(max(note_index, 0), len(starts) - 1)]
    return start if start > 0 else None

def add_full_measure_rest(parent: ET.Element, duration: int) -> None:
    note = child(parent, 'note')
    rest = child(note, 'rest')
    rest.set('measure', 'yes')
    child(note, 'duration', duration)

def side_text_record_for_staff(text_record: dict, staff_index: int, staff_count: int) -> bool:
    record_kind = text_record.get('record_kind_byte')
    scope = text_record.get('scope_or_staff_byte')
    if text_record.get('kind') == 'rehearsal' or record_kind == 3:
        return staff_index == 0
    if isinstance(scope, int) and 0 <= scope < staff_count:
        return scope == staff_index
    return staff_index == 0

def side_text_record_for_display_part(text_record: dict, staff_indices: list[int], part_index: int, staff_count: int) -> bool:
    record_kind = text_record.get('record_kind_byte')
    scope = text_record.get('scope_or_staff_byte')
    if text_record.get('kind') == 'rehearsal' or record_kind == 3:
        return part_index == 0
    if isinstance(scope, int) and 0 <= scope < staff_count:
        return scope in staff_indices
    return part_index == 0

def chord_symbol_for_staff(chord_symbol: dict, staff_index: int, staff_count: int) -> bool:
    scope = chord_symbol.get('scope_or_staff_byte')
    if isinstance(scope, int) and 0 <= scope < staff_count:
        return scope == staff_index
    return staff_index == 0

def chord_symbol_for_display_part(chord_symbol: dict, staff_indices: list[int], part_index: int, staff_count: int) -> bool:
    scope = chord_symbol.get('scope_or_staff_byte')
    if isinstance(scope, int) and 0 <= scope < staff_count:
        return scope in staff_indices
    return part_index == 0

def ensure_identification(root: ET.Element) -> ET.Element:
    identification = root.find('identification')
    if identification is None:
        identification = child(root, 'identification')
    return identification

def ensure_miscellaneous(identification: ET.Element) -> ET.Element:
    miscellaneous = identification.find('miscellaneous')
    if miscellaneous is None:
        miscellaneous = child(identification, 'miscellaneous')
    return miscellaneous

def add_miscellaneous_field(identification: ET.Element, name: str, text: str) -> None:
    text = musicxml_safe_text(text)
    if not text.strip():
        return
    miscellaneous = ensure_miscellaneous(identification)
    field = add_preserved_text(miscellaneous, 'miscellaneous-field', text)
    field.set('name', name)

def add_credit_words(root: ET.Element, credit_type: str, text: str, *, justify: str, valign: str, default_x: int, default_y: int, font_size: int) -> None:
    text = musicxml_safe_text(text)
    if not text.strip():
        return
    credit = child(root, 'credit')
    credit.set('page', '1')
    child(credit, 'credit-type', credit_type)
    words = add_preserved_text(credit, 'credit-words', text)
    words.set('justify', justify)
    words.set('valign', valign)
    words.set('default-x', str(default_x))
    words.set('default-y', str(default_y))
    words.set('font-size', str(font_size))

def add_page_text_credits(root: ET.Element, document_text: dict) -> None:
    title_credit_specs = [('title', 'title', 'center', 600, 1530, 22), ('subtitle', 'subtitle', 'center', 600, 1490, 14), ('composer', 'composer', 'right', 1130, 1450, 12), ('date', 'date', 'center', 600, 1415, 10), ('other', 'other', 'center', 600, 1375, 10)]
    for field_name, credit_type, justify, x, y, font_size in title_credit_specs:
        add_credit_words(root, credit_type, title_page_text(document_text, field_name), justify=justify, valign='top', default_x=x, default_y=y, font_size=font_size)
    page_text_positions = {'left': ('left', 70), 'center': ('center', 600), 'right': ('right', 1130)}
    for kind, y, valign in (('header', 1570, 'top'), ('footer', 45, 'bottom')):
        for field_name, (justify, x) in page_text_positions.items():
            add_credit_words(root, f'{kind}-{field_name}', page_text(document_text, kind, field_name), justify=justify, valign=valign, default_x=x, default_y=y, font_size=10)

def add_score_metadata(root: ET.Element, model: dict) -> None:
    document_text = model.get('document_text', {})
    title = title_page_text(document_text, 'title')
    subtitle = title_page_text(document_text, 'subtitle')
    composer = title_page_text(document_text, 'composer')
    date_text = title_page_text(document_text, 'date')
    other = title_page_text(document_text, 'other')
    if title.strip():
        work = child(root, 'work')
        add_preserved_text(work, 'work-title', title)
        add_preserved_text(root, 'movement-title', title)
    identification = ensure_identification(root)
    if composer.strip():
        creator = add_preserved_text(identification, 'creator', composer)
        creator.set('type', 'composer')
    encoding = child(identification, 'encoding')
    child(encoding, 'software', 'Professional Composer to MusicXML converter')
    for field_name, value in (('professional-composer-title', title), ('professional-composer-subtitle', subtitle), ('professional-composer-composer', composer), ('professional-composer-date', date_text), ('professional-composer-other', other)):
        add_miscellaneous_field(identification, field_name, value)
    for kind in ('header', 'footer'):
        block = document_text.get(kind, {})
        if block.get('flip_odd_even'):
            add_miscellaneous_field(identification, f'professional-composer-{kind}-flip-odd-even', 'true')
        for field_name in ('left', 'center', 'right'):
            add_miscellaneous_field(identification, f'professional-composer-{kind}-{field_name}', page_text(document_text, kind, field_name))
    add_page_text_credits(root, document_text)

def add_note(parent: ET.Element, event: dict, use_diatonic_pitches: bool, active_key_fifths: int, measure_accidental_state: dict[tuple[str, int], int], active_tie_alters: dict[tuple[str, int], int], transpose_info: dict | None, active_clef: dict | None, debug_position_lyrics: bool, voice_number: str | None=None, tie_roles: list[str] | None=None, beam_roles: dict[int, str] | None=None, suppress_unstemmed_slash_notehead: bool=False) -> dict | None:
    note = child(parent, 'note')
    pitch = event.get('pitch')
    accidental = event.get('explicit_accidental')
    effective_tie_roles = tie_roles if tie_roles is not None else grouping_roles(event, 'tie')
    tie_alter = inherited_tie_alter(event, effective_tie_roles, active_tie_alters)
    notehead_info = musicxml_notehead_info(event)
    force_invisible_rest = False
    if suppress_unstemmed_slash_notehead and notehead_info and (notehead_info.get('notehead') == 'slash') and (notehead_info.get('stem') == 'none') and (notehead_info.get('pitch_mode') != 'pitched'):
        notehead_info = None
        force_invisible_rest = True
    if event.get('invisible_rest') or force_invisible_rest:
        note.set('print-object', 'no')
    tie_pitch: dict | None = None
    visible_accidental: str | None = None
    unresolved_position: int | None = None
    source_position: int | None = None
    if force_invisible_rest:
        child(note, 'rest')
    elif notehead_info and notehead_info.get('notehead') == 'slash' and (notehead_info.get('pitch_mode') != 'pitched'):
        add_unpitched_display(note, staff_line_pitch(active_clef))
        if debug_position_lyrics and pitch and ('position_byte' in pitch):
            source_position = pitch['position_byte']
    elif event['kind'] == 'rest':
        child(note, 'rest')
    elif pitch and use_diatonic_pitches and ('diatonic_pitch' in pitch):
        pitch_data = apply_measure_accidental_state(pitch['diatonic_pitch'], accidental, active_key_fifths, measure_accidental_state, tie_alter)
        tie_pitch = pitch_data
        display_pitch = written_pitch_for_transposing_part(pitch_data, transpose_info)
        if accidental is not None:
            visible_accidental = accidental_name_for_pitch(display_pitch)
        add_pitch(note, display_pitch)
        if debug_position_lyrics:
            source_position = pitch['position_byte']
    elif pitch and 'musicxml_pitch' in pitch:
        pitch_data = apply_explicit_accidental(pitch['musicxml_pitch'], accidental)
        if accidental is None and tie_alter is not NO_ALTER_OVERRIDE:
            pitch_data = apply_alter_override(pitch_data, tie_alter)
        tie_pitch = pitch_data
        display_pitch = written_pitch_for_transposing_part(pitch_data, transpose_info)
        if accidental is not None:
            visible_accidental = accidental_name_for_pitch(display_pitch)
        add_pitch(note, display_pitch)
        if debug_position_lyrics and 'position_byte' in pitch:
            source_position = pitch['position_byte']
    else:
        unpitched = child(note, 'unpitched')
        child(unpitched, 'display-step', 'C')
        child(unpitched, 'display-octave', 4)
        if pitch and 'position_byte' in pitch:
            unresolved_position = pitch['position_byte']
    child(note, 'duration', event['effective_ticks'])
    if force_invisible_rest:
        tie_roles = []
    else:
        tie_roles = add_tie_elements(note, event, effective_tie_roles)
    if voice_number is not None:
        child(note, 'voice', voice_number)
    type_name = TYPE_NAMES.get(event['duration_name'])
    if type_name:
        child(note, 'type', type_name)
    for _ in range(event.get('dots', 0)):
        child(note, 'dot')
    if visible_accidental is not None and event['kind'] == 'pitch':
        child(note, 'accidental', visible_accidental)
    add_time_modification(note, event)
    if notehead_info and notehead_info.get('stem'):
        child(note, 'stem', notehead_info['stem'])
    elif has_grouping(event, 'stems_up'):
        child(note, 'stem', 'up')
    elif has_grouping(event, 'stems_down'):
        child(note, 'stem', 'down')
    if unresolved_position is not None:
        child(note, 'notehead', 'x')
        lyric = child(note, 'lyric')
        delta = pitch.get('position_delta_from_observed_middle_c', 0) if pitch else 0
        child(lyric, 'text', f'PC pos 0x{unresolved_position:02X} d{delta:+d}')
    elif notehead_info and notehead_info.get('notehead'):
        child(note, 'notehead', notehead_info['notehead'])
    if not force_invisible_rest:
        add_beam_elements(note, event, beam_roles)
        add_grouping_notations(note, event, tie_roles)
        add_note_symbol_notations(note, event)
    if source_position is not None and pitch:
        add_position_lyric(note, source_position, pitch['position_delta_from_observed_middle_c'])
    return tie_pitch

def build_musicxml(input_path: Path, use_diatonic_pitches: bool=True, debug_position_lyrics: bool=False) -> ET.ElementTree:
    model = sm_build_score_model(input_path)
    staff_count = max(1, model['staff_count'])
    display_parts = display_part_specs(model)
    global_block_indices = exported_block_indices(model)
    root = ET.Element('score-partwise', version='4.0')
    add_score_metadata(root, model)
    part_list = child(root, 'part-list')
    for spec in display_parts:
        score_part = child(part_list, 'score-part')
        score_part.set('id', spec['part_id'])
        metadata = display_part_metadata(model, spec)
        child(score_part, 'part-name', metadata['name'])
        if metadata['abbreviation']:
            child(score_part, 'part-abbreviation', metadata['abbreviation'])
    for part_index, spec in enumerate(display_parts):
        staff_indices = spec['staff_indices']
        primary_staff_index = spec['primary_staff_index']
        layout_prints = display_part_print_breaks(model, staff_indices)
        part = child(root, 'part')
        part.set('id', spec['part_id'])
        staff_states = {staff_index: {'active_key_fifths': 0, 'active_time_signature': {'beats': 4, 'beat_type': 4}, 'active_clef': initial_clef_for_part(model, staff_index), 'initial_transpose': initial_transpose_for_part(model, staff_index), 'active_tie_keys': set(), 'active_tie_alters': {}} for staff_index in staff_indices}
        last_measure: ET.Element | None = None
        active_ending_number: str | None = None
        active_measure_repeat = False
        for block in model['blocks']:
            streams = block['streams']
            globally_exported = block['index'] in global_block_indices
            voice_payloads = []
            primary_key_changed = False
            primary_time_changed = False
            primary_clef_changed = False
            for voice_index, staff_index in enumerate(staff_indices, start=1):
                state = staff_states[staff_index]
                stream = streams[staff_index] if staff_index < len(streams) else None
                stream_state = stream.get('initial_state') if stream else None
                key_signature = stream_state.get('key_signature') if stream_state and stream_state.get('key_signature') else block.get('key_signature')
                next_key_fifths = key_signature['fifths'] if key_signature else state['active_key_fifths']
                key_changed = key_signature is not None and next_key_fifths != state['active_key_fifths']
                state['active_key_fifths'] = next_key_fifths
                time_signature = block.get('time_signature')
                next_time_signature = time_signature or state['active_time_signature']
                time_changed = time_signature is not None and (time_signature.get('beats'), time_signature.get('beat_type'), time_signature.get('symbol')) != (state['active_time_signature'].get('beats'), state['active_time_signature'].get('beat_type'), state['active_time_signature'].get('symbol'))
                state['active_time_signature'] = next_time_signature
                clef_selector = stream_state.get('clef_selector') if stream_state and stream_state.get('clef_selector') else block.get('clef_selector')
                next_clef = clef_selector.get('candidate_musicxml_clef') if clef_selector else state['active_clef']
                clef_changed = clef_selector is not None and next_clef != state['active_clef']
                state['active_clef'] = next_clef
                if staff_index == primary_staff_index:
                    primary_key_changed = key_changed
                    primary_time_changed = time_changed
                    primary_clef_changed = clef_changed
                voice_payloads.append({'staff_index': staff_index, 'voice_number': str(voice_index) if spec['is_merged'] else None, 'stream': stream, 'events': stream['events'] if stream else [], 'measure_repeat': stream.get('measure_repeat') if stream else None, 'suppress_unstemmed_slash_notehead': spec['is_merged'] and staff_byte_value(model, staff_index) == 0, 'state': state})
            primary_state = staff_states[primary_staff_index]
            primary_events = next((payload['events'] for payload in voice_payloads if payload['staff_index'] == primary_staff_index), [])
            has_events = any((payload['events'] for payload in voice_payloads))
            measure_repeat = next((payload['measure_repeat'] for payload in voice_payloads if payload.get('measure_repeat')), None)
            chord_symbols = [chord_symbol for chord_symbol in block.get('chord_symbols', []) if chord_symbol_for_display_part(chord_symbol, staff_indices, part_index, staff_count)]
            side_text_records = [text_record for text_record in block.get('side_text_records', []) if side_text_record_for_display_part(text_record, staff_indices, part_index, staff_count)]
            barline_markers = block.get('barline_markers', [])
            ending_start_number = None
            for payload in voice_payloads:
                ending_start_number = measure_ending_start_number(payload['events'])
                if ending_start_number is not None:
                    break
            ending_stop = any((measure_has_ending_stop(payload['events']) for payload in voice_payloads))
            previous_right_barlines = [marker for marker in barline_markers if marker.get('placement') == 'previous_right']
            left_barlines = [marker for marker in barline_markers if marker['musicxml_location'] == 'left' and marker.get('placement') != 'previous_right']
            right_barlines = [marker for marker in barline_markers if marker['musicxml_location'] == 'right' and marker.get('placement') != 'previous_right']
            layout_print = layout_prints.get(block['index'])
            attrs_changed = block['index'] == 0 or primary_key_changed or primary_time_changed or primary_clef_changed
            if previous_right_barlines and last_measure is not None:
                previous_ending_number = pop_trailing_standalone_ending(last_measure, 'stop')
                add_barline_sequence(last_measure, previous_right_barlines, 'stop' if previous_ending_number is not None else None, previous_ending_number, 'right')
                previous_right_barlines = []
            if not has_events and (not chord_symbols) and (not side_text_records) and (not previous_right_barlines) and right_barlines and (not left_barlines) and (not attrs_changed) and (measure_repeat is None) and (layout_print is None) and (last_measure is not None):
                for marker in right_barlines:
                    add_barline(last_measure, marker)
                continue
            if not has_events and (not chord_symbols) and (not side_text_records) and (not previous_right_barlines) and (not left_barlines) and (not right_barlines) and (not attrs_changed) and (measure_repeat is None) and (layout_print is None) and (not globally_exported):
                continue
            measure = child(part, 'measure')
            measure.set('number', str(block['index'] + 1))
            last_measure = measure
            if layout_print is not None:
                add_layout_print(measure, layout_print)
            if attrs_changed:
                add_attributes(measure, divisions=model['ticks_per_quarter'] if block['index'] == 0 else None, key_fifths=written_key_fifths(primary_state['active_key_fifths'], primary_state['initial_transpose']) if block['index'] == 0 or primary_key_changed else None, time_signature=primary_state['active_time_signature'] if block['index'] == 0 or primary_time_changed else None, clef_info=primary_state['active_clef'] if block['index'] == 0 or primary_clef_changed else None, transpose_info=primary_state['initial_transpose'] if block['index'] == 0 else None)
            if measure_repeat is not None and (not active_measure_repeat):
                add_measure_repeat_style(measure, measure_repeat)
                active_measure_repeat = True
            elif measure_repeat is None and active_measure_repeat:
                add_measure_repeat_style(measure, repeat_type='stop')
                active_measure_repeat = False
            if ending_start_number is not None:
                active_ending_number = ending_start_number
            add_barline_sequence(measure, left_barlines, 'start' if ending_start_number is not None else None, ending_start_number, 'left')
            add_barline_sequence(measure, previous_right_barlines)
            if part_index == 0 and block['index'] == 0:
                add_metronome_direction(measure, model.get('metronome_marking'))
            for text_record in side_text_records:
                add_text_direction(measure, text_record, placement='below' if text_record.get('kind') == 'dynamic' else 'above')
            if chord_symbols:
                total_ticks = max((sum((event['effective_ticks'] for event in payload['events'])) for payload in voice_payloads), default=0)
                for chord_index, chord_symbol in enumerate(chord_symbols):
                    chord_events = events_for_chord_symbol(chord_symbol, voice_payloads, primary_events)
                    offset = note_cursor_harmony_offset(chord_symbol, chord_events)
                    if offset is None and 'tab_note_index' not in chord_symbol:
                        offset = round(total_ticks * chord_index / len(chord_symbols)) if total_ticks and chord_index else None
                    add_harmony(measure, chord_symbol, offset)
            if not has_events:
                add_full_measure_rest(measure, measure_duration_ticks(primary_state['active_time_signature'], model['ticks_per_quarter']))
            previous_voice_duration: int | None = None
            for payload in voice_payloads:
                events = payload['events']
                if not events:
                    continue
                if previous_voice_duration is not None:
                    add_backup(measure, previous_voice_duration)
                state = payload['state']
                measure_accidental_state: dict[tuple[str, int], int] = {}
                beam_roles_by_index = measure_beam_roles(events)
                for event_index, event in enumerate(events):
                    add_event_directions(measure, event)
                    tie_roles = musicxml_tie_roles(event, state['active_tie_keys'])
                    tie_pitch = add_note(measure, event, use_diatonic_pitches, state['active_key_fifths'], measure_accidental_state, state['active_tie_alters'], state['initial_transpose'], state['active_clef'], debug_position_lyrics, payload['voice_number'], tie_roles, beam_roles_by_index.get(event_index), suppress_unstemmed_slash_notehead=payload['suppress_unstemmed_slash_notehead'])
                    update_active_tie_state(event, state['active_tie_keys'], state['active_tie_alters'], tie_pitch)
                previous_voice_duration = sum((event['effective_ticks'] for event in events))
            add_barline_sequence(measure, right_barlines, 'stop' if ending_stop else None, active_ending_number or ending_start_number or '1', 'right')
            if ending_stop:
                active_ending_number = None
    indent(root)
    return ET.ElementTree(root)

def write_musicxml(input_path: Path, output_path: Path, use_diatonic_pitches: bool=True, debug_position_lyrics: bool=False) -> None:
    tree = build_musicxml(input_path, use_diatonic_pitches, debug_position_lyrics)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tree.write(output_path, encoding='utf-8', xml_declaration=True)

def default_output_path(input_path: Path) -> Path:
    return input_path.with_name(input_path.name + '.musicxml')

def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description="Convert a Professional Composer document to MusicXML."
    )
    parser.add_argument("input", type=Path, help="Professional Composer document")
    parser.add_argument("output", nargs="?", type=Path, help="Output .musicxml path")
    args = parser.parse_args(argv[1:])

    output_path = args.output if args.output else default_output_path(args.input)
    write_musicxml(args.input, output_path)
    print(output_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
