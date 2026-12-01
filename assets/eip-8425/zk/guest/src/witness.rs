// SPDX-License-Identifier: CC0-1.0

const CONTEXT_BYTES: usize = 32 + 8 + 20 + 32;
pub const MAX_BYTES: usize = 2 + 64 + 4 * u8::MAX as usize + CONTEXT_BYTES;

/// Decode the seed, big-endian child indices and request fields shared by the guest and prover.
pub fn decode(input: &[u8]) -> Option<(&[u8], &[[u8; 4]], &[u8; CONTEXT_BYTES])> {
    let (&[seed_len, depth], rest) = input.split_first_chunk::<2>()?;
    if !(16..=64).contains(&seed_len) {
        return None;
    }
    let (seed, rest) = rest.split_at_checked(usize::from(seed_len))?;
    let (indices, context) = rest.split_last_chunk::<CONTEXT_BYTES>()?;
    let (path, remainder) = indices.as_chunks::<4>();
    (path.len() == usize::from(depth) && remainder.is_empty()).then_some((seed, path, context))
}
