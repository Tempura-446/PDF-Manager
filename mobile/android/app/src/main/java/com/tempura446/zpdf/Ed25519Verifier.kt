// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import java.math.BigInteger
import java.security.MessageDigest
import java.util.Base64

/**
 * Pure-Kotlin RFC 8032 Ed25519 signature verifier for ZPDF `.sig` release checksum signatures.
 *
 * Matches the desktop `pdfmanager/relsign.py` format (`zpdf-ed25519-v1` header,
 * domain-separated `zpdf-release-v1\n` + raw `.sha256` bytes, X.509 SubjectPublicKeyInfo PEM).
 */
object Ed25519Verifier {
    const val SIGNATURE_HEADER = "zpdf-ed25519-v1"
    private val DOMAIN = "zpdf-release-v1\n".toByteArray(Charsets.US_ASCII)

    // RFC 8410 Ed25519 SPKI DER header (12 bytes before the 32-byte raw public key)
    private val SPKI_PREFIX = byteArrayOf(
        0x30, 0x2a, 0x30, 0x05, 0x06, 0x03, 0x2b, 0x65, 0x70, 0x03, 0x21, 0x00,
    )

    // Twisted Edwards curve Edwards25519 constants: -x^2 + y^2 = 1 + d * x^2 * y^2 (mod p)
    private val P: BigInteger = BigInteger.ONE.shiftLeft(255).subtract(BigInteger.valueOf(19))
    private val L: BigInteger = BigInteger.ONE.shiftLeft(252)
        .add(BigInteger("27742317777372353535851937790883648493"))
    private val D: BigInteger = BigInteger("-121665")
        .multiply(BigInteger.valueOf(121666).modInverse(P))
        .mod(P)
    private val K_CONST: BigInteger = BigInteger.valueOf(2).multiply(D).mod(P)
    private val SQRT_M1: BigInteger = BigInteger.valueOf(2).modPow(
        P.subtract(BigInteger.ONE).shiftRight(2),
        P,
    )

    // Standard base point B = (Gx, Gy) per RFC 8032 Section 5.1
    private val B_X: BigInteger = BigInteger(
        "15112221349535400772501151409588531511454012693041857206046113283949847762202"
    )
    private val B_Y: BigInteger = BigInteger(
        "46316835694926478169428394003475163141307993866256225615783033603165251855960"
    )
    private val BASE_POINT = Point(B_X, B_Y, BigInteger.ONE, B_X.multiply(B_Y).mod(P))
    private val NEUTRAL_POINT = Point(BigInteger.ZERO, BigInteger.ONE, BigInteger.ONE, BigInteger.ZERO)

    private data class Point(
        val x: BigInteger,
        val y: BigInteger,
        val z: BigInteger,
        val t: BigInteger,
    )

    fun parsePublicKeyPem(pem: String): ByteArray {
        val cleaned = pem.lines()
            .map { it.trim() }
            .filter { it.isNotEmpty() && !it.startsWith("-----") }
            .joinToString("")
        if (cleaned.isEmpty()) {
            throw SecurityException("No Ed25519 release public key configured")
        }
        val der = try {
            Base64.getDecoder().decode(cleaned)
        } catch (exc: IllegalArgumentException) {
            throw SecurityException("Release public key is not valid Base64", exc)
        }
        if (der.size != 44 || !der.copyOfRange(0, 12).contentEquals(SPKI_PREFIX)) {
            throw SecurityException("Release public key is not a valid Ed25519 SubjectPublicKeyInfo PEM")
        }
        return der.copyOfRange(12, 44)
    }

    fun verifyChecksumSignature(
        sha256Bytes: ByteArray,
        signatureText: String,
        publicKeyPem: String,
    ) {
        val pubKey = parsePublicKeyPem(publicKeyPem)
        val lines = signatureText.lines()
            .map { it.trim() }
            .filter { it.isNotEmpty() }
        if (lines.size != 2 || lines[0] != SIGNATURE_HEADER) {
            throw SecurityException("Release signature has an unrecognised format")
        }
        val sigBytes = try {
            Base64.getDecoder().decode(lines[1])
        } catch (exc: IllegalArgumentException) {
            throw SecurityException("Release signature is not valid Base64", exc)
        }
        if (sigBytes.size != 64) {
            throw SecurityException("Release signature has invalid length")
        }
        val msg = ByteArray(DOMAIN.size + sha256Bytes.size)
        System.arraycopy(DOMAIN, 0, msg, 0, DOMAIN.size)
        System.arraycopy(sha256Bytes, 0, msg, DOMAIN.size, sha256Bytes.size)
        if (!verifyRaw(pubKey, msg, sigBytes)) {
            throw SecurityException("Release Ed25519 signature verification failed")
        }
    }

    /**
     * Pure RFC 8032 Section 5.1.7 verification. Accepts a 32-byte public key,
     * arbitrary message, and 64-byte `(R || S)` signature.
     */
    fun verifyRaw(publicKey32: ByteArray, message: ByteArray, signature64: ByteArray): Boolean {
        if (publicKey32.size != 32 || signature64.size != 64) return false

        val aPoint = decodePoint(publicKey32) ?: return false
        val rBytes = signature64.copyOfRange(0, 32)
        val rPoint = decodePoint(rBytes) ?: return false

        val s = decodeLittleEndian(signature64.copyOfRange(32, 64))
        if (s < BigInteger.ZERO || s >= L) return false

        val sha512 = MessageDigest.getInstance("SHA-512")
        sha512.update(rBytes)
        sha512.update(publicKey32)
        sha512.update(message)
        val k = decodeLittleEndian(sha512.digest()).mod(L)

        val lhs = scalarMult(BASE_POINT, s)
        val rhs = pointAdd(rPoint, scalarMult(aPoint, k))
        return pointsEqual(lhs, rhs)
    }

    private fun decodeLittleEndian(bytes: ByteArray): BigInteger {
        val be = ByteArray(bytes.size)
        for (i in bytes.indices) {
            be[bytes.size - 1 - i] = bytes[i]
        }
        return BigInteger(1, be)
    }

    private fun decodePoint(enc: ByteArray): Point? {
        if (enc.size != 32) return null
        val signBit = (enc[31].toInt() ushr 7) and 1
        val yBytes = enc.copyOf()
        yBytes[31] = (yBytes[31].toInt() and 0x7F).toByte()
        val y = decodeLittleEndian(yBytes)
        if (y >= P) return null

        val y2 = y.multiply(y).mod(P)
        val u = y2.subtract(BigInteger.ONE).mod(P)
        val v = D.multiply(y2).add(BigInteger.ONE).mod(P)

        // Candidate square root x = (u * v^3) * (u * v^7)^((p - 5) / 8)
        // Equivalently u * v^3 * (u * v^7)^((P-5)/8); RFC 8032 standard formula:
        // x = u * v^(-1) sqrt: x = u * v^3 * (u * v^7)^((P-5)/8) mod P
        val v3 = v.modPow(BigInteger.valueOf(3), P)
        val v7 = v3.multiply(v3).mod(P).multiply(v).mod(P)
        val uv3 = u.multiply(v3).mod(P)
        val uv7 = u.multiply(v7).mod(P)
        val exp = P.subtract(BigInteger.valueOf(5)).shiftRight(3)
        var x = uv3.multiply(uv7.modPow(exp, P)).mod(P)

        val vx2 = v.multiply(x).mod(P).multiply(x).mod(P)
        if (vx2 != u) {
            x = x.multiply(SQRT_M1).mod(P)
            val vx2Alt = v.multiply(x).mod(P).multiply(x).mod(P)
            if (vx2Alt != u) {
                return null
            }
        }
        if (x == BigInteger.ZERO && signBit == 1) return null
        if (x.testBit(0) != (signBit == 1)) {
            x = if (x == BigInteger.ZERO) BigInteger.ZERO else P.subtract(x)
        }
        return Point(x, y, BigInteger.ONE, x.multiply(y).mod(P))
    }

    // Complete extended twisted Edwards addition for a = -1 (RFC 8032 Section 5.1.4)
    private fun pointAdd(p: Point, q: Point): Point {
        val a = p.y.subtract(p.x).multiply(q.y.subtract(q.x)).mod(P)
        val b = p.y.add(p.x).multiply(q.y.add(q.x)).mod(P)
        val c = K_CONST.multiply(p.t).mod(P).multiply(q.t).mod(P)
        val d = BigInteger.valueOf(2).multiply(p.z).mod(P).multiply(q.z).mod(P)
        val e = b.subtract(a).mod(P)
        val f = d.subtract(c).mod(P)
        val g = d.add(c).mod(P)
        val h = b.add(a).mod(P)
        return Point(
            x = e.multiply(f).mod(P),
            y = g.multiply(h).mod(P),
            z = f.multiply(g).mod(P),
            t = e.multiply(h).mod(P),
        )
    }

    private fun scalarMult(pt: Point, scalar: BigInteger): Point {
        var result = NEUTRAL_POINT
        var base = pt
        val bits = scalar.bitLength()
        for (i in 0 until bits) {
            if (scalar.testBit(i)) {
                result = pointAdd(result, base)
            }
            base = pointAdd(base, base)
        }
        return result
    }

    private fun pointsEqual(p: Point, q: Point): Boolean {
        val xEq = p.x.multiply(q.z).mod(P) == q.x.multiply(p.z).mod(P)
        val yEq = p.y.multiply(q.z).mod(P) == q.y.multiply(p.z).mod(P)
        return xEq && yEq
    }
}
