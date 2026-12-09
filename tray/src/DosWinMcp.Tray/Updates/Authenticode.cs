// dos-win-mcp's own: a file's Authenticode signature, for SignaturePolicy (DosWinMcp.Tray.Core).
//
// WinVerifyTrust with the generic Authenticode policy (WINTRUST_ACTION_GENERIC_VERIFY_V2), no UI and no revocation
// check: the signature, the certificate chain to a trusted root and the timestamp. Windows may fetch a root certificate
// it does not have yet from Windows Update while it builds the chain, as it does when a signed file is opened; a
// cache-only check would call a release's own setup invalid on a PC that has not seen that root. The signer's name is
// the leaf certificate's simple name (its CN), as packaging/windows/verify-signatures.ps1 reads it.
//
//   Unsigned  the file has no signature (TRUST_E_NOSIGNATURE with a "no signature" last error, or a file type that
//             cannot carry one)
//   Valid     WinVerifyTrust returned 0
//   Invalid   anything else: a signature is present and does not verify (tampered, untrusted root, expired without a
//             timestamp), or the file could not be read

using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.Cryptography.X509Certificates;

namespace DosWinMcp.Tray.Updates;

internal sealed class Authenticode : IAuthenticode
{
    private const uint WTD_UI_NONE = 2;
    private const uint WTD_REVOKE_NONE = 0;
    private const uint WTD_CHOICE_FILE = 1;
    private const uint WTD_STATEACTION_VERIFY = 1;
    private const uint WTD_STATEACTION_CLOSE = 2;
    private const int TRUST_E_NOSIGNATURE = unchecked((int)0x800B0100);
    private const int TRUST_E_SUBJECT_FORM_UNKNOWN = unchecked((int)0x800B0003);
    private const int TRUST_E_PROVIDER_UNKNOWN = unchecked((int)0x800B0001);
    private static readonly Guid GenericVerifyV2 = new("00AAC56B-CD44-11d0-8CC2-00C04FC295EE");

    public SignatureInfo Inspect(string path)
    {
        if (!File.Exists(path)) return new SignatureInfo(SignatureStatus.Invalid, null, "the file is missing");
        int result, lastError;
        var file = new WINTRUST_FILE_INFO { cbStruct = (uint)Marshal.SizeOf<WINTRUST_FILE_INFO>() };
        var data = new WINTRUST_DATA { cbStruct = (uint)Marshal.SizeOf<WINTRUST_DATA>() };
        var pathPtr = Marshal.StringToHGlobalUni(path);
        var filePtr = IntPtr.Zero;
        var dataPtr = IntPtr.Zero;
        try
        {
            file.pcwszFilePath = pathPtr;
            filePtr = Marshal.AllocHGlobal(Marshal.SizeOf<WINTRUST_FILE_INFO>());
            Marshal.StructureToPtr(file, filePtr, false);
            data.dwUIChoice = WTD_UI_NONE;
            data.fdwRevocationChecks = WTD_REVOKE_NONE;
            data.dwUnionChoice = WTD_CHOICE_FILE;
            data.pFile = filePtr;
            data.dwStateAction = WTD_STATEACTION_VERIFY;
            dataPtr = Marshal.AllocHGlobal(Marshal.SizeOf<WINTRUST_DATA>());
            Marshal.StructureToPtr(data, dataPtr, false);
            var action = GenericVerifyV2;
            result = WinVerifyTrust(IntPtr.Zero, ref action, dataPtr);
            lastError = Marshal.GetLastPInvokeError();
            // Close the state WinVerifyTrust opened.
            var opened = Marshal.PtrToStructure<WINTRUST_DATA>(dataPtr);
            opened.dwStateAction = WTD_STATEACTION_CLOSE;
            Marshal.StructureToPtr(opened, dataPtr, true);
            _ = WinVerifyTrust(IntPtr.Zero, ref action, dataPtr);
        }
        finally
        {
            if (dataPtr != IntPtr.Zero) Marshal.FreeHGlobal(dataPtr);
            if (filePtr != IntPtr.Zero) Marshal.FreeHGlobal(filePtr);
            Marshal.FreeHGlobal(pathPtr);
        }

        if (result is TRUST_E_SUBJECT_FORM_UNKNOWN or TRUST_E_PROVIDER_UNKNOWN
            || (result == TRUST_E_NOSIGNATURE && lastError is TRUST_E_NOSIGNATURE or TRUST_E_SUBJECT_FORM_UNKNOWN or TRUST_E_PROVIDER_UNKNOWN))
            return new SignatureInfo(SignatureStatus.Unsigned, null, "not signed");
        var signer = SignerOf(path);
        return result == 0
            ? new SignatureInfo(SignatureStatus.Valid, signer, "valid")
            : new SignatureInfo(SignatureStatus.Invalid, signer, $"WinVerifyTrust 0x{result:X8}");
    }

    /// <summary>The leaf certificate's simple name (CN), or null.</summary>
    private static string? SignerOf(string path)
    {
        try
        {
#pragma warning disable SYSLIB0057 // No X509CertificateLoader replacement reads an Authenticode signer.
            using var cert = new X509Certificate2(X509Certificate.CreateFromSignedFile(path));
#pragma warning restore SYSLIB0057
            var name = cert.GetNameInfo(X509NameType.SimpleName, forIssuer: false);
            return string.IsNullOrWhiteSpace(name) ? null : name;
        }
        catch (CryptographicException)
        {
            return null;
        }
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct WINTRUST_FILE_INFO
    {
        public uint cbStruct;
        public IntPtr pcwszFilePath;
        public IntPtr hFile;
        public IntPtr pgKnownSubject;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct WINTRUST_DATA
    {
        public uint cbStruct;
        public IntPtr pPolicyCallbackData;
        public IntPtr pSIPClientData;
        public uint dwUIChoice;
        public uint fdwRevocationChecks;
        public uint dwUnionChoice;
        public IntPtr pFile;
        public uint dwStateAction;
        public IntPtr hWVTStateData;
        public IntPtr pwszURLReference;
        public uint dwProvFlags;
        public uint dwUIContext;
        public IntPtr pSignatureSettings;
    }

    [DefaultDllImportSearchPaths(DllImportSearchPath.System32)]
    [DllImport("wintrust.dll", SetLastError = true)]
    private static extern int WinVerifyTrust(IntPtr hwnd, ref Guid pgActionID, IntPtr pWVTData);
}
