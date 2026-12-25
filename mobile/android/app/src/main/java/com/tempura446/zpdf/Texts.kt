// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import androidx.annotation.StringRes
import java.io.FileNotFoundException
import java.io.IOException
import java.net.SocketException
import java.net.SocketTimeoutException
import java.net.UnknownHostException

/** Goes wrong where no [Context] is at hand: [text] is what people read, the message is for the log. */
class SaidException(@StringRes val text: Int, message: String) : IllegalStateException(message)

/** ZPDF on the computer was there, but didn't do what it was asked. */
class ComputerSaidNoException(val code: Int) : IOException("HTTP $code")

/** What went wrong, for a sentence such as "Couldn't save: …", never "null". */
internal fun Throwable.said(context: Context): String = when (this) {
    is SaidException -> context.getString(text)
    is ComputerSaidNoException -> context.getString(R.string.computer_answer, code)
    is FileNotFoundException, is SecurityException -> context.getString(R.string.cant_read)
    is SocketException, is SocketTimeoutException, is UnknownHostException -> context.getString(R.string.no_answer)
    is PdfPasswordRequiredException -> context.getString(R.string.needs_password)
    else -> message?.takeIf { it.isNotBlank() } ?: javaClass.simpleName
}
