// SPDX-License-Identifier: CC0-1.0

pub const CONTEXT_BYTES: usize = 32 + 8 + 20;
pub const MAX_BYTES: usize = 2 + 64 + 4 * u8::MAX as usize + CONTEXT_BYTES;
pub const MAX_PRESALE_SEED_BYTES: usize = 1024;

type Witness<'a> = (&'a [u8], Option<&'a [[u8; 4]]>, &'a [u8; CONTEXT_BYTES]);

/// Decode the seed, optional BIP-32 path and request context.
pub fn decode(input: &[u8]) -> Option<Witness<'_>> {
    let (payload, context) = input.split_last_chunk::<CONTEXT_BYTES>()?;
    let (&seed_len, rest) = payload.split_first()?;
    if seed_len == 0 {
        let (len, seed) = rest.split_first_chunk::<2>()?;
        let len = usize::from(u16::from_be_bytes(*len));
        return (len == seed.len() && (1..=MAX_PRESALE_SEED_BYTES).contains(&len))
            .then_some((seed, None, context));
    }
    if !(16..=64).contains(&seed_len) {
        return None;
    }
    let (&depth, rest) = rest.split_first()?;
    let (seed, indices) = rest.split_at_checked(usize::from(seed_len))?;
    let (path, remainder) = indices.as_chunks::<4>();
    (path.len() == usize::from(depth) && remainder.is_empty()).then_some((
        seed,
        Some(path),
        context,
    ))
}
