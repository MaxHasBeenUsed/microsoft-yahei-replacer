param(
    [string]$OutJson = ""
)

$ErrorActionPreference = "Stop"

# --- OS info ---
$cv = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion'
$osInfo = [ordered]@{
    product_name           = $cv.ProductName
    display_version        = $cv.DisplayVersion
    current_build          = $cv.CurrentBuild
    ubr                    = $cv.UBR
    processor_architecture = $env:PROCESSOR_ARCHITECTURE
}

# --- Disk inventory ---
$fontsDir = "C:\Windows\Fonts"
$diskFiles = @()
Get-ChildItem -Path $fontsDir -Filter "msyh*" -ErrorAction SilentlyContinue | Sort-Object Name | ForEach-Object {
    $links = @()
    try {
        $raw = & fsutil hardlink list $_.FullName 2>&1
        if ($LASTEXITCODE -eq 0) {
            $links = @($raw | ForEach-Object { "$_".Trim() } | Where-Object { $_ })
        }
    } catch {
        $links = @()
    }
    $diskFiles += [ordered]@{
        name      = $_.Name
        full_path = $_.FullName
        size      = $_.Length
        hardlinks = $links
    }
}

# --- Registry inventory ---
$fontsKey = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts'
$regFonts = [ordered]@{}
$fontsKey.PSObject.Properties | Where-Object { $_.Name -notmatch '^PS' } | ForEach-Object {
    $n = $_.Name
    $v = "$($_.Value)"
    if ($n -match 'yahei|msyh|雅黑' -or $v -match 'msyh') {
        $regFonts[$n] = $v
    }
}

$sysLinkKey = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\FontLink\SystemLink'
$sysLinkHits = [ordered]@{}
$sysLinkKey.PSObject.Properties | Where-Object { $_.Name -notmatch '^PS' } | ForEach-Object {
    $vals = @($_.Value)
    $matching = @($vals | Where-Object { "$_" -match 'msyh' })
    if ($matching.Count -gt 0) {
        $sysLinkHits[$_.Name] = $matching
    }
}

# --- DirectWrite + GDI native probe ---
$csharp = @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;

public static class DWriteGdiProbe
{
    private const int DWRITE_FACTORY_TYPE_SHARED = 0;
    private const int DWRITE_INFORMATIONAL_STRING_VERSION_STRINGS = 2;
    private const int DWRITE_READING_DIRECTION_LEFT_TO_RIGHT = 0;
    private const uint HEAD_TABLE_TAG = 0x64616568; // 'head' in little-endian DWORD order

    private static readonly Guid IID_IDWriteFactory2 = new Guid("0439fc60-ca44-4994-8dee-3a9af7b732ec");
    private static readonly Guid IID_IDWriteLocalFontFileLoader = new Guid("b2d9f3ec-c9fe-4a11-a2ec-d86208f7c0a2");

    [DllImport("dwrite.dll", PreserveSig = true)]
    private static extern int DWriteCreateFactory(
        int factoryType,
        ref Guid iid,
        [MarshalAs(UnmanagedType.IUnknown)] out object factory);

    [DllImport("gdi32.dll")]
    private static extern IntPtr CreateCompatibleDC(IntPtr hdc);

    [DllImport("gdi32.dll")]
    private static extern bool DeleteDC(IntPtr hdc);

    [DllImport("gdi32.dll", CharSet = CharSet.Unicode)]
    private static extern IntPtr CreateFontW(
        int cHeight, int cWidth, int cEscapement, int cOrientation, int cWeight,
        uint bItalic, uint bUnderline, uint bStrikeOut, uint iCharSet,
        uint iOutPrecision, uint iClipPrecision, uint iQuality, uint iPitchAndFamily,
        string pszFaceName);

    [DllImport("gdi32.dll")]
    private static extern IntPtr SelectObject(IntPtr hdc, IntPtr hObject);

    [DllImport("gdi32.dll")]
    private static extern bool DeleteObject(IntPtr hObject);

    [DllImport("gdi32.dll")]
    private static extern uint GetFontData(IntPtr hdc, uint dwTable, uint dwOffset, byte[] lpvBuffer, uint cbData);

    // IDWriteFactory2 vtable: IUnknown (3) + IDWriteFactory (21) + IDWriteFactory1 (2) + IDWriteFactory2 (5)
    [ComImport, Guid("0439fc60-ca44-4994-8dee-3a9af7b732ec"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IDWriteFactory2
    {
        // IDWriteFactory (slots 3..23)
        [PreserveSig] int GetSystemFontCollection(out IDWriteFontCollection fontCollection, [MarshalAs(UnmanagedType.Bool)] bool checkForUpdates);
        void CreateCustomFontCollection();
        void RegisterFontCollectionLoader();
        void UnregisterFontCollectionLoader();
        void CreateFontFileReference();
        void CreateCustomFontFileReference();
        void CreateFontFace();
        void CreateRenderingParams();
        void CreateMonitorRenderingParams();
        void CreateCustomRenderingParams();
        void RegisterFontFileLoader();
        void UnregisterFontFileLoader();
        void CreateTextFormat();
        void CreateTypography();
        void GetGdiInterop();
        void CreateTextLayout();
        void CreateGdiCompatibleTextLayout();
        void CreateEllipsisTrimmingSign();
        void CreateTextAnalyzer();
        void CreateNumberSubstitution();
        void CreateGlyphRunAnalysis();
        // IDWriteFactory1 (slots 24..25)
        void GetEudcFontCollection();
        void CreateCustomRenderingParams1();
        // IDWriteFactory2 (slots 26..30)
        [PreserveSig] int GetSystemFontFallback(out IDWriteFontFallback fontFallback);
    }

    // IDWriteFontCollection (slots 3..6)
    [ComImport, Guid("a84cee02-3eea-4eee-a827-87c1a02a0fcc"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IDWriteFontCollection
    {
        [PreserveSig] uint GetFontFamilyCount();
        [PreserveSig] int GetFontFamily(uint index, out IDWriteFontFamily fontFamily);
        [PreserveSig] int FindFamilyName([MarshalAs(UnmanagedType.LPWStr)] string familyName, out uint index, [MarshalAs(UnmanagedType.Bool)] out bool exists);
        [PreserveSig] int GetFontFromFontFace();
    }

    // IDWriteFontFamily : IDWriteFontList (slots 3..6)
    [ComImport, Guid("da20d8ef-812a-4c43-9802-62ec4abd7add"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IDWriteFontFamily
    {
        // IDWriteFontList
        [PreserveSig] int GetFontCollection(out IDWriteFontCollection fontCollection);
        [PreserveSig] uint GetFontCount();
        [PreserveSig] int GetFont(uint index, out IDWriteFont font);
        // IDWriteFontFamily
        [PreserveSig] int GetFamilyNames(out IDWriteLocalizedStrings names);
    }

    // IDWriteFont (slots 3..16)
    [ComImport, Guid("acd16696-8c14-4f5d-877e-fe3fc1d32737"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IDWriteFont
    {
        [PreserveSig] int GetFontFamily(out IDWriteFontFamily fontFamily);
        [PreserveSig] int GetWeight();
        [PreserveSig] int GetStretch();
        [PreserveSig] int GetStyle();
        [PreserveSig] [return: MarshalAs(UnmanagedType.Bool)] bool IsSymbolFont();
        [PreserveSig] int GetFaceNames(out IDWriteLocalizedStrings names);
        [PreserveSig] int GetInformationalStrings(int informationalStringID, out IDWriteLocalizedStrings informationalStrings, [MarshalAs(UnmanagedType.Bool)] out bool exists);
        [PreserveSig] int GetSimulations();
        void GetMetrics();
        void HasCharacter();
        [PreserveSig] int CreateFontFace(out IDWriteFontFace fontFace);
    }

    // IDWriteFontFace (slots 3..17)
    [ComImport, Guid("5f49804d-7024-4d43-bfa9-d25984f53849"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IDWriteFontFace
    {
        [PreserveSig] int GetType();
        [PreserveSig] int GetFiles(ref uint numberOfFiles, [Out, MarshalAs(UnmanagedType.LPArray, SizeParamIndex = 0)] IDWriteFontFile[] fontFiles);
        [PreserveSig] uint GetIndex();
    }

    // IDWriteFontFile (slots 3..5)
    [ComImport, Guid("739d886a-cef5-47dc-8769-1a8b41bebbb0"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IDWriteFontFile
    {
        [PreserveSig] int GetReferenceKey(out IntPtr fontFileReferenceKey, out uint fontFileReferenceKeySize);
        [PreserveSig] int GetLoader(out IntPtr fontFileLoader);
        void Analyze();
    }

    // IDWriteLocalFontFileLoader : IDWriteFontFileLoader (slots 3..6)
    [ComImport, Guid("b2d9f3ec-c9fe-4a11-a2ec-d86208f7c0a2"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IDWriteLocalFontFileLoader
    {
        // IDWriteFontFileLoader
        void CreateStreamFromKey();
        // IDWriteLocalFontFileLoader
        [PreserveSig] int GetFilePathLengthFromKey(IntPtr fontFileReferenceKey, uint fontFileReferenceKeySize, out uint filePathLength);
        [PreserveSig] int GetFilePathFromKey(IntPtr fontFileReferenceKey, uint fontFileReferenceKeySize, [Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder filePath, uint filePathSize);
        void GetLastWriteTimeFromKey();
    }

    // IDWriteLocalizedStrings (slots 3..8)
    [ComImport, Guid("08256209-099a-4b34-b86d-c22b110e7771"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IDWriteLocalizedStrings
    {
        [PreserveSig] uint GetCount();
        [PreserveSig] int FindLocaleName([MarshalAs(UnmanagedType.LPWStr)] string localeName, out uint index, [MarshalAs(UnmanagedType.Bool)] out bool exists);
        [PreserveSig] int GetLocaleNameLength(uint index, out uint length);
        [PreserveSig] int GetLocaleName(uint index, [Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder localeName, uint size);
        [PreserveSig] int GetStringLength(uint index, out uint length);
        [PreserveSig] int GetString(uint index, [Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder stringBuffer, uint size);
    }

    // IDWriteFontFallback (slot 3)
    [ComImport, Guid("efa008f9-f7a1-48bf-b05c-f224713cc0ff"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IDWriteFontFallback
    {
        [PreserveSig] int MapCharacters(
            IDWriteTextAnalysisSource analysisSource,
            uint textPosition,
            uint textLength,
            IDWriteFontCollection baseFontCollection,
            [MarshalAs(UnmanagedType.LPWStr)] string baseFamilyName,
            int baseWeight,
            int baseStyle,
            int baseStretch,
            out uint mappedLength,
            out IDWriteFont mappedFont,
            out float scale);
    }

    // IDWriteTextAnalysisSource (slots 3..7)
    [ComImport, Guid("688e1a58-5094-47c8-adc8-fbcea60ae92b"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IDWriteTextAnalysisSource
    {
        [PreserveSig] int GetTextAtPosition(uint textPosition, out IntPtr textString, out uint textLength);
        [PreserveSig] int GetTextBeforePosition(uint textPosition, out IntPtr textString, out uint textLength);
        [PreserveSig] int GetParagraphReadingDirection();
        [PreserveSig] int GetLocaleName(uint textPosition, out uint textLength, out IntPtr localeName);
        [PreserveSig] int GetNumberSubstitution(uint textPosition, out uint textLength, out IntPtr numberSubstitution);
    }

    [ComVisible(true), ClassInterface(ClassInterfaceType.None)]
    private sealed class SimpleTextSource : IDWriteTextAnalysisSource, IDisposable
    {
        private readonly string _text;
        private readonly string _locale;
        private readonly IntPtr _textPtr;
        private readonly IntPtr _localePtr;

        public SimpleTextSource(string text, string locale)
        {
            _text = text;
            _locale = locale;
            _textPtr = Marshal.StringToHGlobalUni(_text);
            _localePtr = Marshal.StringToHGlobalUni(_locale);
        }

        public int GetTextAtPosition(uint textPosition, out IntPtr textString, out uint textLength)
        {
            if (textPosition >= _text.Length)
            {
                textString = IntPtr.Zero;
                textLength = 0;
            }
            else
            {
                textString = IntPtr.Add(_textPtr, (int)textPosition * 2);
                textLength = (uint)(_text.Length - textPosition);
            }
            return 0;
        }

        public int GetTextBeforePosition(uint textPosition, out IntPtr textString, out uint textLength)
        {
            if (textPosition == 0 || textPosition > _text.Length)
            {
                textString = IntPtr.Zero;
                textLength = 0;
            }
            else
            {
                textString = _textPtr;
                textLength = textPosition;
            }
            return 0;
        }

        public int GetParagraphReadingDirection() => DWRITE_READING_DIRECTION_LEFT_TO_RIGHT;

        public int GetLocaleName(uint textPosition, out uint textLength, out IntPtr localeName)
        {
            textLength = textPosition < _text.Length ? (uint)(_text.Length - textPosition) : 0;
            localeName = _localePtr;
            return 0;
        }

        public int GetNumberSubstitution(uint textPosition, out uint textLength, out IntPtr numberSubstitution)
        {
            textLength = textPosition < _text.Length ? (uint)(_text.Length - textPosition) : 0;
            numberSubstitution = IntPtr.Zero;
            return 0;
        }

        public void Dispose()
        {
            Marshal.FreeHGlobal(_textPtr);
            Marshal.FreeHGlobal(_localePtr);
        }
    }

    private static string ReadLocalizedString(IDWriteLocalizedStrings strings)
    {
        if (strings == null || strings.GetCount() == 0) return "";
        uint idx = 0;
        bool exists = false;
        strings.FindLocaleName("en-us", out idx, out exists);
        if (!exists) idx = 0;
        uint len = 0;
        if (strings.GetStringLength(idx, out len) != 0) return "";
        var sb = new StringBuilder((int)len + 1);
        if (strings.GetString(idx, sb, len + 1) != 0) return "";
        return sb.ToString();
    }

    private static List<string> GetFontFilePaths(IDWriteFontFace face)
    {
        var paths = new List<string>();
        uint count = 0;
        int hr = face.GetFiles(ref count, null);
        if (hr != 0 || count == 0) return paths;

        var files = new IDWriteFontFile[count];
        hr = face.GetFiles(ref count, files);
        if (hr != 0) return paths;

        for (int i = 0; i < count; i++)
        {
            IntPtr keyPtr;
            uint keySize;
            if (files[i].GetReferenceKey(out keyPtr, out keySize) != 0) continue;

            IntPtr loaderUnk;
            if (files[i].GetLoader(out loaderUnk) != 0 || loaderUnk == IntPtr.Zero) continue;

            try
            {
                Guid iidLocal = IID_IDWriteLocalFontFileLoader;
                IntPtr localPtr;
                if (Marshal.QueryInterface(loaderUnk, in iidLocal, out localPtr) == 0 && localPtr != IntPtr.Zero)
                {
                    try
                    {
                        var local = (IDWriteLocalFontFileLoader)Marshal.GetObjectForIUnknown(localPtr);
                        uint pathLen = 0;
                        if (local.GetFilePathLengthFromKey(keyPtr, keySize, out pathLen) == 0)
                        {
                            var sb = new StringBuilder((int)pathLen + 1);
                            if (local.GetFilePathFromKey(keyPtr, keySize, sb, pathLen + 1) == 0)
                            {
                                paths.Add(sb.ToString());
                            }
                        }
                    }
                    finally
                    {
                        Marshal.Release(localPtr);
                    }
                }
            }
            finally
            {
                Marshal.Release(loaderUnk);
            }
        }
        return paths;
    }

    private static Dictionary<string, object> DescribeFont(IDWriteFont font)
    {
        var info = new Dictionary<string, object>();
        info["weight"] = font.GetWeight();
        info["stretch"] = font.GetStretch();
        info["style"] = font.GetStyle();
        info["simulations"] = font.GetSimulations();

        IDWriteFontFamily fam;
        if (font.GetFontFamily(out fam) == 0 && fam != null)
        {
            IDWriteLocalizedStrings famNames;
            if (fam.GetFamilyNames(out famNames) == 0)
            {
                info["family"] = ReadLocalizedString(famNames);
            }
        }

        IDWriteLocalizedStrings verStrings;
        bool hasVer;
        if (font.GetInformationalStrings(DWRITE_INFORMATIONAL_STRING_VERSION_STRINGS, out verStrings, out hasVer) == 0 && hasVer)
        {
            info["version"] = ReadLocalizedString(verStrings);
        }
        else
        {
            info["version"] = "";
        }

        IDWriteFontFace face;
        if (font.CreateFontFace(out face) == 0 && face != null)
        {
            info["ttc_index"] = face.GetIndex();
            info["file_paths"] = GetFontFilePaths(face);
        }
        else
        {
            info["ttc_index"] = -1;
            info["file_paths"] = new List<string>();
        }
        return info;
    }

    public static Dictionary<string, object> Run()
    {
        var result = new Dictionary<string, object>();

        Guid iidFactory = IID_IDWriteFactory2;
        object factoryObj;
        int hr = DWriteCreateFactory(DWRITE_FACTORY_TYPE_SHARED, ref iidFactory, out factoryObj);
        if (hr != 0) throw new COMException("DWriteCreateFactory(IDWriteFactory2) failed", hr);
        var factory = (IDWriteFactory2)factoryObj;

        IDWriteFontCollection collection;
        hr = factory.GetSystemFontCollection(out collection, true);
        if (hr != 0) throw new COMException("GetSystemFontCollection failed", hr);

        // 1. DirectWrite system font collection enumeration
        var familiesResult = new Dictionary<string, object>();
        string[] targetFamilies = new[] { "Microsoft YaHei", "Microsoft YaHei UI" };
        foreach (string familyName in targetFamilies)
        {
            uint index;
            bool exists;
            hr = collection.FindFamilyName(familyName, out index, out exists);
            if (hr != 0) throw new COMException("FindFamilyName failed for " + familyName, hr);

            var faces = new List<Dictionary<string, object>>();
            if (exists)
            {
                IDWriteFontFamily family;
                hr = collection.GetFontFamily(index, out family);
                if (hr != 0) throw new COMException("GetFontFamily failed for " + familyName, hr);

                uint fontCount = family.GetFontCount();
                for (uint i = 0; i < fontCount; i++)
                {
                    IDWriteFont font;
                    if (family.GetFont(i, out font) == 0 && font != null)
                    {
                        faces.Add(DescribeFont(font));
                    }
                }
            }
            familiesResult[familyName] = faces;
        }
        result["dwrite_families"] = familiesResult;

        // 2. DirectWrite system font fallback probe
        IDWriteFontFallback fallback;
        hr = factory.GetSystemFontFallback(out fallback);
        if (hr != 0) throw new COMException("GetSystemFontFallback failed", hr);

        var fallbackResults = new List<Dictionary<string, object>>();
        string[] baseFamilies = new[] { "Segoe UI", "Segoe UI Variable" };
        string[] locales = new[] { "en-US", "zh-CN" };
        const string probeText = "\u4E2D\u6587\u6D4B\u8BD5"; // "中文测试"

        foreach (string baseFam in baseFamilies)
        {
            foreach (string loc in locales)
            {
                using (var src = new SimpleTextSource(probeText, loc))
                {
                    uint mappedLen;
                    IDWriteFont mappedFont;
                    float scale;
                    hr = fallback.MapCharacters(
                        src, 0, (uint)probeText.Length,
                        collection, baseFam, 400, 0, 5,
                        out mappedLen, out mappedFont, out scale);

                    var entry = new Dictionary<string, object>();
                    entry["base_family"] = baseFam;
                    entry["locale"] = loc;
                    entry["text"] = probeText;
                    entry["hresult"] = hr;
                    entry["mapped_length"] = mappedLen;
                    entry["scale"] = scale;
                    if (hr == 0 && mappedFont != null)
                    {
                        entry["mapped"] = DescribeFont(mappedFont);
                    }
                    else
                    {
                        entry["mapped"] = null;
                    }
                    fallbackResults.Add(entry);
                }
            }
        }
        result["dwrite_fallback"] = fallbackResults;

        // 3. GDI head.fontRevision probe
        var gdiResults = new List<Dictionary<string, object>>();
        IntPtr hdc = CreateCompatibleDC(IntPtr.Zero);
        if (hdc == IntPtr.Zero) throw new InvalidOperationException("CreateCompatibleDC failed");
        try
        {
            int[] weights = new[] { 290, 400, 700 };
            foreach (string familyName in targetFamilies)
            {
                foreach (int w in weights)
                {
                    IntPtr hFont = CreateFontW(-16, 0, 0, 0, w, 0, 0, 0, 1 /* DEFAULT_CHARSET */, 0, 0, 0, 0, familyName);
                    if (hFont == IntPtr.Zero) continue;
                    IntPtr prev = SelectObject(hdc, hFont);
                    try
                    {
                        var buf = new byte[8];
                        uint read = GetFontData(hdc, HEAD_TABLE_TAG, 0, buf, 8);
                        string revStr = "";
                        double? revVal = null;
                        if (read == 8)
                        {
                            int major = (buf[4] << 8) | buf[5];
                            int minor = (buf[6] << 8) | buf[7];
                            double val = major + (minor / 65536.0);
                            revVal = Math.Round(val, 4);
                            revStr = val.ToString("0.000", System.Globalization.CultureInfo.InvariantCulture);
                        }
                        var gdiEntry = new Dictionary<string, object>();
                        gdiEntry["family"] = familyName;
                        gdiEntry["requested_weight"] = w;
                        gdiEntry["bytes_read"] = read;
                        gdiEntry["head_font_revision"] = revVal;
                        gdiEntry["head_font_revision_str"] = revStr;
                        gdiResults.Add(gdiEntry);
                    }
                    finally
                    {
                        SelectObject(hdc, prev);
                        DeleteObject(hFont);
                    }
                }
            }
        }
        finally
        {
            DeleteDC(hdc);
        }
        result["gdi_head_revisions"] = gdiResults;

        return result;
    }
}
'@

Add-Type -TypeDefinition $csharp -Language CSharp
$native = [DWriteGdiProbe]::Run()

$report = [ordered]@{
    timestamp_utc      = (Get-Date).ToUniversalTime().ToString("o")
    os                 = $osInfo
    disk_msyh          = $diskFiles
    registry_fonts     = $regFonts
    system_link_count  = $sysLinkHits.Count
    system_link_sample = [ordered]@{}
    dwrite_families    = $native["dwrite_families"]
    dwrite_fallback    = $native["dwrite_fallback"]
    gdi_head_revisions = $native["gdi_head_revisions"]
}

$sysLinkHits.Keys | Select-Object -First 10 | ForEach-Object {
    $report.system_link_sample[$_] = $sysLinkHits[$_]
}
$sysLinkHits.Keys | Where-Object { $_ -like 'Segoe UI Variable*' } | ForEach-Object {
    $report.system_link_sample[$_] = $sysLinkHits[$_]
}

# --- Console summary ---
Write-Output "=== OS ==="
Write-Output "$($osInfo.product_name) | DisplayVersion=$($osInfo.display_version) | Build=$($osInfo.current_build).$($osInfo.ubr) | Arch=$($osInfo.processor_architecture)"

Write-Output "=== Disk C:\Windows\Fonts\msyh* ==="
foreach ($f in $diskFiles) {
    $hl = if ($f.hardlinks.Count -gt 0) { $f.hardlinks -join ", " } else { "(no hardlinks / access denied)" }
    Write-Output "$($f.name) | $($f.size) B | $hl"
}

Write-Output "=== HKLM Fonts (YaHei/msyh) ==="
foreach ($k in $regFonts.Keys) {
    Write-Output "$k = $($regFonts[$k])"
}

Write-Output "=== FontLink\SystemLink hits ==="
Write-Output "Total entries referencing msyh: $($sysLinkHits.Count)"

Write-Output "=== DirectWrite GetSystemFontCollection ==="
foreach ($famName in $report.dwrite_families.Keys) {
    $faces = $report.dwrite_families[$famName]
    Write-Output "Family: $famName ($($faces.Count) faces)"
    foreach ($face in $faces) {
        $paths = ($face["file_paths"] -join "; ")
        Write-Output "  w=$($face['weight']) s=$($face['style']) sim=$($face['simulations']) idx=$($face['ttc_index']) ver='$($face['version'])' => $paths"
    }
}

Write-Output "=== DirectWrite IDWriteFontFallback (中文测试) ==="
foreach ($fb in $report.dwrite_fallback) {
    $m = $fb["mapped"]
    if ($null -ne $m) {
        $paths = ($m["file_paths"] -join "; ")
        Write-Output "  base='$($fb['base_family'])' loc='$($fb['locale'])' => fam='$($m['family'])' w=$($m['weight']) idx=$($m['ttc_index']) ver='$($m['version'])' => $paths"
    } else {
        Write-Output "  base='$($fb['base_family'])' loc='$($fb['locale'])' => NULL (hr=0x$($fb['hresult'].ToString('X8')))"
    }
}

Write-Output "=== GDI head.fontRevision ==="
foreach ($g in $report.gdi_head_revisions) {
    Write-Output "  $($g['family']) w=$($g['requested_weight']) => $($g['head_font_revision_str']) (bytes=$($g['bytes_read']))"
}

if ($OutJson) {
    $parent = Split-Path -Parent $OutJson
    if ($parent -and -not (Test-Path $parent)) {
        New-Item -ItemType Directory -Path $parent -Force | Out-Null
    }
    $report | ConvertTo-Json -Depth 10 | Set-Content -Path $OutJson -Encoding UTF8
    Write-Output "Wrote JSON report: $OutJson"
}
