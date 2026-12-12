"""Project-local x87 corrections for the shared pcrecomp lifter.

FCOM/FUCOM/FTST update the x87 status word, not integer EFLAGS. MW's
0x81CDC6 sound routine schedules CMP channel,-1; FUCOMPP; JNE: replacing
the CMP flags sends the all-channel sentinel through a single-channel write,
overwriting its effects callback at voice+0x118 with a floating-point gain.
Keep the integer lazy flags until TEST/SAHF explicitly transfers the status.

FIST/FISTP to a 16-bit operand store the x87 "integer indefinite" 0x8000
when the rounded value is out of range (or NaN). The shared lifter emits
`(int16_t)fp_to_int(x)`, which is undefined in C and on ARM64 becomes a
saturating 32-bit convert followed by truncation, so an overflow wraps
(+33000 -> -32536). GinsuSynthData::GetSamples (0x4E1740), the engine
granular synth, relies on the x86 result: fistp word; cmp cx,8000h; jnz;
then clamps to +32767/-32768 from the float's sign. Wrapped samples skip
that clamp and every loud engine/NOS peak became a full-scale click
(the crackle in issues #738, #788 and #1062).
"""
from lift32 import Lifter as BaseLifter

_FIST16 = ' = (int16_t)fp_to_int('


class Lifter(BaseLifter):
    def _lift_instruction(self, insn):
        if insn.mnemonic in {'fist', 'fistp'}:
            return [self._x87_fist16(line)
                    for line in super()._lift_instruction(insn)]
        if insn.mnemonic not in {'fcom', 'fcomp', 'fcompp',
                                 'fucom', 'fucomp', 'fucompp', 'ftst'}:
            return super()._lift_instruction(insn)
        state, seq = self._flag_state, self._flag_seq
        lines = super()._lift_instruction(insn)
        self._flag_state, self._flag_seq = state, seq
        return [line for line in lines
                if line != '_flag_a = (uint32_t)_fpu_cmp; _flag_b = 0;']

    @staticmethod
    def _x87_fist16(line):
        # `MEM16(addr) = (int16_t)fp_to_int(src); /* comment */`
        if not line.startswith('MEM16(') or _FIST16 not in line:
            return line
        dest, rest = line.split(_FIST16, 1)
        src, sep, comment = rest.rpartition('); ')
        if not sep:
            src, comment = rest[:-2], ''
        return (f"{{ double _fi = fp_to_int({src}); {dest} = "
                f"(_fi >= -32768.0 && _fi <= 32767.0) ? (uint16_t)(int16_t)_fi "
                f": (uint16_t)0x8000u; }} {comment}").rstrip()
