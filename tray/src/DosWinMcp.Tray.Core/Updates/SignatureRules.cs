// dos-win-mcp's own: how WinVerifyTrust's answer and the file itself make a SignatureInfo (the tray's Authenticode
// class calls WinVerifyTrust; the decision is here, so it is tested on Linux).
//
// "Unsigned" is the lenient answer (an unsigned tray takes an unsigned setup, and an unsigned tray honours the test
// hook), so it needs two things: WinVerifyTrust says the file has no signature it knows, AND the file carries no
// embedded signature (a PE file's security directory is empty, and no signer certificate can be read from it). A file
// that carries a signature WinVerifyTrust cannot use is Invalid, which counts as signed, and so gets the strict rules.

using System.Buffers.Binary;

namespace DosWinMcp.Tray.Updates;

public static class SignatureRules
{
    public const int TrustENoSignature = unchecked((int)0x800B0100);
    public const int TrustESubjectFormUnknown = unchecked((int)0x800B0003);
    public const int TrustEProviderUnknown = unchecked((int)0x800B0001);

    /// <summary>
    /// The signature, from WinVerifyTrust's <paramref name="result"/> and last error, whether the file carries an
    /// embedded signature at all, and the signer certificate's common name when one could be read.
    /// </summary>
    public static SignatureInfo Classify(int result, int lastError, bool hasEmbeddedSignature, string? signer)
    {
        if (result == 0) return new SignatureInfo(SignatureStatus.Valid, signer, "valid");
        var saysNone = result is TrustESubjectFormUnknown or TrustEProviderUnknown
                       || (result == TrustENoSignature && lastError is TrustENoSignature or TrustESubjectFormUnknown or TrustEProviderUnknown);
        if (saysNone && !hasEmbeddedSignature && signer is null) return new SignatureInfo(SignatureStatus.Unsigned, null, "not signed");
        return new SignatureInfo(SignatureStatus.Invalid, signer,
            $"WinVerifyTrust 0x{result:X8}{(saysNone ? ", but the file carries a signature" : "")}");
    }

    /// <summary>
    /// True when <paramref name="file"/> is a PE file whose security directory (the Authenticode signature) is not
    /// empty. False for a PE file with none, and for anything that is not a PE file. Reads only the headers.
    /// </summary>
    public static bool HasSecurityDirectory(Stream file)
    {
        ArgumentNullException.ThrowIfNull(file);
        try
        {
            Span<byte> dos = stackalloc byte[64];
            if (!ReadAt(file, 0, dos) || dos[0] != (byte)'M' || dos[1] != (byte)'Z') return false;
            var peOffset = BinaryPrimitives.ReadInt32LittleEndian(dos[0x3C..]);
            if (peOffset <= 0 || peOffset > 1 << 20) return false;
            Span<byte> coff = stackalloc byte[24];
            if (!ReadAt(file, peOffset, coff) || coff[0] != (byte)'P' || coff[1] != (byte)'E' || coff[2] != 0 || coff[3] != 0) return false;
            var optionalSize = BinaryPrimitives.ReadUInt16LittleEndian(coff[20..]);
            var optional = new byte[optionalSize];
            if (optionalSize < 2 || !ReadAt(file, peOffset + 24, optional)) return false;
            var magic = BinaryPrimitives.ReadUInt16LittleEndian(optional);
            int countAt, directoriesAt;
            switch (magic)
            {
                case 0x10b: countAt = 92; directoriesAt = 96; break; // PE32
                case 0x20b: countAt = 108; directoriesAt = 112; break; // PE32+
                default: return false;
            }
            const int security = 4;
            var entry = directoriesAt + security * 8;
            if (optionalSize < entry + 8 || BinaryPrimitives.ReadUInt32LittleEndian(optional.AsSpan(countAt)) <= security) return false;
            var address = BinaryPrimitives.ReadUInt32LittleEndian(optional.AsSpan(entry));
            var size = BinaryPrimitives.ReadUInt32LittleEndian(optional.AsSpan(entry + 4));
            return address != 0 && size != 0;
        }
        catch (Exception ex) when (ex is IOException or NotSupportedException or ObjectDisposedException)
        {
            return false;
        }
    }

    private static bool ReadAt(Stream file, long offset, Span<byte> buffer)
    {
        if (offset + buffer.Length > file.Length) return false;
        file.Seek(offset, SeekOrigin.Begin);
        file.ReadExactly(buffer);
        return true;
    }
}
