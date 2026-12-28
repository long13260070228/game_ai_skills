// Roslyn runs in the Visual Studio scripting host. No game code, build targets or analyzers execute.
using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Text;
using System.Text.RegularExpressions;
using System.Security.Cryptography;
using System.Web.Script.Serialization;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;

/// <summary>Only local source paths and reference metadata from the inspected project are used.</summary>
public sealed class ReviewInputs
{
    public string[] Sources { get; set; }
    public string[] References { get; set; }
    public string[] Symbols { get; set; }
    public string[] Owners { get; set; }
    public string[] Lookup { get; set; }
    public string[] Paths { get; set; }
    public string Root { get; set; }
}

/// <summary>Use original definitions to distinguish overloads and closed generic callers.</summary>
string MethodId(IMethodSymbol method)
{
    return (method.ReducedFrom ?? method).OriginalDefinition.ToDisplayString();
}

string TypeId(INamedTypeSymbol type)
{
    return type.OriginalDefinition.ToDisplayString();
}

string SourceSite(SyntaxNode node)
{
    var span = node.GetLocation().GetLineSpan();
    return span.Path + ":" + (span.StartLinePosition.Line + 1);
}

/// <summary>Fingerprint source spans to separate changed declarations from pre-existing style debt.</summary>
string Fingerprint(SyntaxNode node)
{
    using (var digest = SHA256.Create())
    {
        return Convert.ToBase64String(digest.ComputeHash(Encoding.UTF8.GetBytes(node.ToFullString())));
    }
}

/// <summary>Require an adjacent explanation, skipping attribute syntax but not earlier declarations.</summary>
bool HasComment(SyntaxNode node)
{
    var trivia = node.GetLeadingTrivia().ToFullString().TrimEnd();
    return trivia.EndsWith("*/") || Regex.IsMatch(trivia, @"(?:^|\n)\s*//[^\n]*\S$");
}

bool InLoop(SyntaxNode node)
{
    return node.Ancestors().TakeWhile(x => !(x is AnonymousFunctionExpressionSyntax ||
        x is LocalFunctionStatementSyntax || x is BaseMethodDeclarationSyntax)).Any(x =>
        x is ForStatementSyntax || x is CommonForEachStatementSyntax ||
        x is WhileStatementSyntax || x is DoStatementSyntax);
}

var json = new JavaScriptSerializer { MaxJsonLength = Int32.MaxValue };
var input = json.Deserialize<ReviewInputs>(File.ReadAllText(Args[0]));
var parseOptions = CSharpParseOptions.Default.WithPreprocessorSymbols(input.Symbols);
var trees = input.Sources.Select(file => CSharpSyntaxTree.ParseText(
    File.ReadAllText(Path.Combine(input.Root, file), Encoding.UTF8).Replace("\r\n", "\n"), parseOptions, file)).ToArray();
var compilation = CSharpCompilation.Create("GameEx_Project", trees,
    input.References.Select(path => MetadataReference.CreateFromFile(path)),
    new CSharpCompilationOptions(OutputKind.DynamicallyLinkedLibrary, allowUnsafe: true));
var selected = new HashSet<string>(input.Owners);
var lookup = new HashSet<string>(input.Lookup ?? new string[0]);
var types = new List<object>();
var methods = new List<object>();
var edges = new Dictionary<string, object>();
var calls = new List<object>();
var findings = new List<object>();
var unresolved = new List<string>();
var methodNames = new HashSet<string>();
var ownTypes = new HashSet<string>();
var files = new Dictionary<string, string>();
var declarationPaths = new Dictionary<string, List<string>>();

/// <summary>Keep field, event and property contracts distinct from their usage contexts.</summary>
IEnumerable<ISymbol> DataMembers(SemanticModel model, MemberDeclarationSyntax member)
{
    if (member is BaseFieldDeclarationSyntax field)
    {
        foreach (var variable in field.Declaration.Variables)
        {
            var value = model.GetDeclaredSymbol(variable);
            if (value != null) yield return value;
        }
    }
    else if (member is BasePropertyDeclarationSyntax)
    {
        var value = model.GetDeclaredSymbol(member);
        if (value != null) yield return value;
    }
}

string DataId(ISymbol symbol)
{
    return symbol.OriginalDefinition.ToDisplayString();
}

string Contract(ISymbol symbol)
{
    var format = SymbolDisplayFormat.CSharpErrorMessageFormat
        .WithMemberOptions(SymbolDisplayMemberOptions.IncludeAccessibility |
            SymbolDisplayMemberOptions.IncludeModifiers | SymbolDisplayMemberOptions.IncludeType |
            SymbolDisplayMemberOptions.IncludeParameters | SymbolDisplayMemberOptions.IncludeContainingType |
            SymbolDisplayMemberOptions.IncludeConstantValue);
    var suffix = symbol is IPropertySymbol property ?
        " get=" + property.GetMethod?.DeclaredAccessibility + " set=" + property.SetMethod?.DeclaredAccessibility : "";
    return symbol.Kind + " " + symbol.ToDisplayString(format) + suffix;
}

/// <summary>Identify the exact accessor or field initializer that contains a use.</summary>
string DataContext(SemanticModel model, MemberDeclarationSyntax member, SyntaxNode node)
{
    if (member is BaseFieldDeclarationSyntax)
    {
        var variable = node.AncestorsAndSelf().OfType<VariableDeclaratorSyntax>()
            .FirstOrDefault(v => v.Parent?.Parent == member);
        var field = variable == null ? null : model.GetDeclaredSymbol(variable);
        return field == null ? "" : DataId(field) + ".init";
    }
    if (!(member is BasePropertyDeclarationSyntax)) return "";
    var symbol = model.GetDeclaredSymbol(member);
    if (symbol == null) return "";
    var accessor = node.AncestorsAndSelf().OfType<AccessorDeclarationSyntax>().FirstOrDefault();
    var suffix = accessor?.Keyword.ValueText ??
        (node.AncestorsAndSelf().Any(n => n is EqualsValueClauseSyntax) ? "init" : "get");
    return DataId(symbol) + "." + suffix;
}

// Select complete types up front, including partial declarations in earlier files.
var paths = new HashSet<string>(input.Paths ?? new string[0], StringComparer.OrdinalIgnoreCase);
foreach (var tree in trees.Where(t => paths.Contains(t.FilePath)))
{
    var model = compilation.GetSemanticModel(tree);
    foreach (var decl in tree.GetRoot().DescendantNodes().OfType<TypeDeclarationSyntax>())
    {
        var symbol = model.GetDeclaredSymbol(decl);
        if (symbol != null) selected.Add(TypeId(symbol));
    }
}
if (lookup.Count != 0)
{
    foreach (var tree in trees)
    {
        var model = compilation.GetSemanticModel(tree);
        foreach (var item in tree.GetRoot().DescendantNodes().OfType<MemberDeclarationSyntax>())
            foreach (var data in DataMembers(model, item))
                if (lookup.Contains(data.Name) && data.DeclaredAccessibility != Accessibility.Private)
                    selected.Add(TypeId(data.ContainingType));
        foreach (var declaration in tree.GetRoot().DescendantNodes().OfType<MethodDeclarationSyntax>())
        {
            if (!lookup.Contains(declaration.Identifier.ValueText)) continue;
            var method = model.GetDeclaredSymbol(declaration) as IMethodSymbol;
            if (method != null && method.DeclaredAccessibility != Accessibility.Private)
                selected.Add(TypeId(method.ContainingType));
        }
    }
}

/// <summary>Collect references with a stable symbol key. Source lines are evidence, not identity.</summary>
void AddFinding(string owner, string method, SyntaxNode node, string group, string detail, string label = "")
{
    findings.Add(new { owner, method, site = SourceSite(node), group, detail, label, loop = InLoop(node),
        deferred = node.Ancestors().Any(n => n is AnonymousFunctionExpressionSyntax || n is LocalFunctionStatementSyntax) });
}

bool Local(INamedTypeSymbol symbol)
{
    return symbol != null && SymbolEqualityComparer.Default.Equals(symbol.ContainingAssembly, compilation.Assembly);
}

/// <summary>Read declarations first so earlier files can safely reference later types.</summary>
foreach (var tree in trees)
{
    var model = compilation.GetSemanticModel(tree);
    var auto = Regex.IsMatch(tree.FilePath, @"(?i)(\.g|\.designer|\.generated)\.cs$") ||
        tree.GetRoot().GetLeadingTrivia().ToFullString().Contains("<auto-generated");
    foreach (var type in tree.GetRoot().DescendantNodes().OfType<TypeDeclarationSyntax>())
    {
        var symbol = model.GetDeclaredSymbol(type);
        if (symbol == null) continue;
        var owner = TypeId(symbol);
        files[owner] = tree.FilePath;
        if (!declarationPaths.ContainsKey(owner)) declarationPaths[owner] = new List<string>();
        declarationPaths[owner].Add(tree.FilePath);
        if (!selected.Contains(symbol.Name) && !selected.Contains(owner)) continue;
        ownTypes.Add(owner);
        types.Add(new { owner, name = symbol.Name, site = SourceSite(type), generated = auto, digest = Fingerprint(type) });
        if (!auto && type is ClassDeclarationSyntax && !HasComment(type))
            AddFinding(owner, "", type, "class-comment", symbol.Name);
        if (!auto && !Regex.IsMatch(symbol.Name, symbol.TypeKind == TypeKind.Interface ? "^I[A-Z]" : "^[A-Z]"))
            AddFinding(owner, "", type, "naming", symbol.Name, "type");
        foreach (var member in type.Members)
        {
            foreach (var data in DataMembers(model, member))
            {
                methodNames.Add(data.Name);
                methods.Add(new { owner, id = DataId(data), name = data.Name, signature = Contract(data),
                    site = SourceSite(member), digest = Fingerprint(member), kind = data.Kind.ToString(),
                    visibility = data.DeclaredAccessibility.ToString(), documented = HasComment(member) });
            }
            if (member is FieldDeclarationSyntax field && !auto)
            {
                foreach (var variable in field.Declaration.Variables)
                {
                    var fs = model.GetDeclaredSymbol(variable) as IFieldSymbol;
                    if (fs == null) continue;
                    var serial = fs.GetAttributes().Any(a =>
                        a.AttributeClass?.Name == "SerializeField" || a.AttributeClass?.Name == "SerializeReference" ||
                        a.AttributeClass?.Name == "FormerlySerializedAsAttribute");
                    var exposed = fs.DeclaredAccessibility == Accessibility.Public;
                    if (!Regex.IsMatch(fs.Name, exposed || fs.IsConst ? "^[A-Z]" : "^_[a-z]"))
                        AddFinding(owner, "", variable, "naming", fs.Name, "field");
                    if (serial || (exposed && !fs.IsStatic && !fs.IsConst && !fs.IsReadOnly))
                        AddFinding(owner, "", variable, "rename", fs.Name, serial ? "attribute" : "public-field");
                }
            }
            if (member is PropertyDeclarationSyntax property && !auto)
            {
                var ps = model.GetDeclaredSymbol(property);
                if (ps != null && !ps.IsOverride && !Regex.IsMatch(ps.Name,
                    ps.DeclaredAccessibility == Accessibility.Public ? "^[A-Z]" : "^_[a-z]"))
                    AddFinding(owner, "", property, "naming", ps.Name, "property");
            }
            if (!(member is BaseMethodDeclarationSyntax decl)) continue;
            var ms = model.GetDeclaredSymbol(decl) as IMethodSymbol;
            if (ms == null) continue;
            var id = MethodId(ms);
            methodNames.Add(ms.Name);
            var bodyStart = decl.Body?.SpanStart ?? decl.ExpressionBody?.SpanStart ?? decl.Span.End;
            var start = decl.AttributeLists.Count == 0 ? decl.SpanStart : decl.AttributeLists.Last().Span.End;
            var signature = tree.GetText().ToString(Microsoft.CodeAnalysis.Text.TextSpan.FromBounds(start, bodyStart)).Trim();
            methods.Add(new { owner, id, name = ms.Name, signature, site = SourceSite(decl), digest = Fingerprint(decl),
                bodyOffset = decl.Body?.OpenBraceToken.Span.End ?? decl.ExpressionBody?.ArrowToken.Span.End ?? -1,
                visibility = ms.DeclaredAccessibility.ToString(), documented = HasComment(decl) });
            if (!auto && ms.MethodKind == MethodKind.Ordinary && !ms.IsOverride && !Regex.IsMatch(ms.Name, "^[A-Z]"))
                AddFinding(owner, id, decl, "naming", ms.Name, "method");
            if (!auto && !HasComment(decl) && (ms.DeclaredAccessibility == Accessibility.Public ||
                ms.IsOverride || Regex.IsMatch(ms.Name, "^(On|Request|Claim|Load|Save|Refresh|Release|Dispose|Reset|Init|Tick|Update|Bind|Send|Handle)")))
                AddFinding(owner, id, decl, "method-comment", ms.Name);
            if (!auto)
            {
                foreach (var arg in ms.Parameters)
                    if (!Regex.IsMatch(arg.Name, "^[a-z]|^_$"))
                        AddFinding(owner, id, decl, "naming", arg.Name, "parameter");
                foreach (var local in decl.DescendantNodes().OfType<VariableDeclaratorSyntax>())
                    if (!Regex.IsMatch(local.Identifier.ValueText, "^[a-z]|^_$"))
                        AddFinding(owner, id, local, "naming", local.Identifier.ValueText, "local");
            }
        }
    }
}

/// <summary>Follow direct source dependencies and references, including inherited and extension methods.</summary>
foreach (var tree in trees)
{
    var model = compilation.GetSemanticModel(tree);
    foreach (var type in tree.GetRoot().DescendantNodes().OfType<TypeDeclarationSyntax>())
    {
        var ownerSymbol = model.GetDeclaredSymbol(type);
        if (ownerSymbol == null) continue;
        var owner = TypeId(ownerSymbol);
        var review = ownTypes.Contains(owner);
        foreach (var member in type.ChildNodes().Where(x => !(x is BaseTypeDeclarationSyntax)))
        {
            var context = member is BaseMethodDeclarationSyntax decl ?
                model.GetDeclaredSymbol(decl) as IMethodSymbol : null;
            var enclosing = context == null ? null : MethodId(context);
            foreach (var node in member.DescendantNodesAndSelf())
            {
                if (!(node is ExpressionSyntax || node is ConstructorInitializerSyntax)) continue;
                var method = enclosing ?? (member is MemberDeclarationSyntax item ? DataContext(model, item, node) : "");
                if (node is BaseObjectCreationExpressionSyntax || node is ConstructorInitializerSyntax)
                {
                    var ctor = model.GetSymbolInfo(node).Symbol as IMethodSymbol;
                    if (ctor != null && Local(ctor.ContainingType))
                    {
                        var dest = TypeId(ctor.ContainingType);
                        var key = owner + "\n" + dest;
                        if (owner != dest && !edges.ContainsKey(key))
                            edges[key] = new { owner, dest, site = SourceSite(node) };
                        if (ownTypes.Contains(dest))
                            calls.Add(new { owner, method, dest, target = MethodId(ctor), site = SourceSite(node),
                                kind = "call", loop = InLoop(node), deferred = node.Ancestors().Any(x =>
                                    x is AnonymousFunctionExpressionSyntax || x is LocalFunctionStatementSyntax) });
                    }
                }
                if (node is SimpleNameSyntax name)
                {
                    var info = model.GetSymbolInfo(name);
                    var symbol = info.Symbol;
                    var target = symbol as IMethodSymbol;
                    if (target != null) target = target.ReducedFrom ?? target;
                    var to = symbol as INamedTypeSymbol ?? target?.ContainingType ??
                        ((symbol is IFieldSymbol || symbol is IPropertySymbol || symbol is IEventSymbol) ?
                            symbol.ContainingType : null);
                    if (Local(to))
                    {
                        var dest = TypeId(to);
                        if (owner != dest)
                        {
                            var key = owner + "\n" + dest;
                            if (!edges.ContainsKey(key))
                                edges[key] = new { owner, dest, site = SourceSite(name) };
                        }
                        if (ownTypes.Contains(dest) && (symbol is IFieldSymbol || symbol is IEventSymbol ||
                                                       symbol is IPropertySymbol))
                        {
                            var receiver = name.Parent is MemberAccessExpressionSyntax access && access.Name == name
                                ? (SyntaxNode)access : name;
                            var assign = receiver.Parent as AssignmentExpressionSyntax;
                            var write = (assign != null && assign.Left == receiver) ||
                                receiver.Parent is PostfixUnaryExpressionSyntax ||
                                receiver.Parent?.IsKind(SyntaxKind.PreIncrementExpression) == true ||
                                receiver.Parent?.IsKind(SyntaxKind.PreDecrementExpression) == true;
                            var read = !write || assign == null || !assign.IsKind(SyntaxKind.SimpleAssignmentExpression);
                            var deferred = node.Ancestors().Any(x =>
                                x is AnonymousFunctionExpressionSyntax || x is LocalFunctionStatementSyntax);
                            var id = DataId(symbol);
                            calls.Add(new { owner, method, dest, target = id, site = SourceSite(name),
                                kind = write ? (read ? "readWrite" : "write") : "read", loop = InLoop(name), deferred });
                            if (symbol is IPropertySymbol property)
                            {
                                if (read && property.GetMethod != null)
                                    calls.Add(new { owner, method, dest, target = id + ".get", site = SourceSite(name),
                                        kind = "call", loop = InLoop(name), deferred });
                                if (write && property.SetMethod != null)
                                    calls.Add(new { owner, method, dest, target = id + ".set", site = SourceSite(name),
                                        kind = "call", loop = InLoop(name), deferred });
                            }
                        }
                        if (target != null && ownTypes.Contains(dest))
                        {
                            var receiver = name.Parent is MemberAccessExpressionSyntax access ? (SyntaxNode)access : name;
                            var invoke = receiver.Parent is InvocationExpressionSyntax call && call.Expression == receiver;
                            var kind = invoke ? "call" : "reference";
                            calls.Add(new { owner, method, dest, target = MethodId(target), site = SourceSite(name),
                                kind, offset = name.SpanStart, loop = InLoop(name), deferred = name.Ancestors().Any(x =>
                                    x is AnonymousFunctionExpressionSyntax || x is LocalFunctionStatementSyntax) });
                        }
                    }
                    if (symbol == null && methodNames.Contains(name.Identifier.ValueText) &&
                        (info.CandidateSymbols.Length > 0 || name.Parent is MemberAccessExpressionSyntax))
                        unresolved.Add(SourceSite(name) + " " + name.Identifier.ValueText);
                }
                if (!review || method.Length == 0) continue;
                if (node is InvocationExpressionSyntax invocation)
                {
                    var invoked = model.GetSymbolInfo(invocation).Symbol as IMethodSymbol;
                    if (invoked == null) continue;
                    var word = invoked.Name;
                    var host = invoked.ContainingType?.Name ?? "";
                    var label = host + "." + word;
                    if (Regex.IsMatch(word, "^(RemoveAllListeners|RemoveListener|AddListener|ShowGiftBoxWin|PlayButtonClick|Schedule|Unschedule|Release|Kill|RunAction|StopAllActions|SetResponseCallbackSafe|SetResponseCallbackUnsafe|Send|SendQuiet|CloseMe|Destroy|SetActive|Invoke)$"))
                        AddFinding(owner, method, node, "effect", label);
                    if (Regex.IsMatch(word, "^(Find|GetComponent|GetComponentsInChildren|GetComponentInChildren|GetComponentInParent|GetComponents|Instantiate|Destroy|LoadPrefab|LoadPrefabAsync|LoadSprite|LoadStuffSprite|LoadAssetSync|LoadAssetAsync|ForceRebuildLayoutImmediate|SetActive|ToString|Format|ToList|ToArray|OrderBy|Where|Select|GetMethod|GetField)$"))
                        AddFinding(owner, method, node, "cost", label);
                }
                if (node is AssignmentExpressionSyntax assignment)
                {
                    var lhs = model.GetSymbolInfo(assignment.Left).Symbol;
                    if (lhs is IEventSymbol) AddFinding(owner, method, node, "effect", lhs.Name + assignment.OperatorToken.Text);
                    if (lhs is IPropertySymbol && Regex.IsMatch(lhs.Name, "^(text|sprite|sizeDelta|anchoredPosition|normalizedValue)$"))
                        AddFinding(owner, method, node, "cost", lhs.ContainingType.Name + "." + lhs.Name + "=");
                }
                if (node is BaseObjectCreationExpressionSyntax creation)
                {
                    var created = model.GetTypeInfo(creation).Type;
                    if (created?.IsReferenceType == true) AddFinding(owner, method, node, "cost", "new " + created.Name);
                }
                if (node is ArrayCreationExpressionSyntax || node is ImplicitArrayCreationExpressionSyntax ||
                    node is InterpolatedStringExpressionSyntax)
                    AddFinding(owner, method, node, "cost", node.Kind().ToString());
            }
        }
    }
}

var errors = compilation.GetDiagnostics().Where(d => d.Severity == DiagnosticSeverity.Error).ToArray();
File.WriteAllText(Args[1], json.Serialize(new { types, methods, calls, filesByType = files, declarationPaths,
    edges = edges.Values.ToList(),
    findings, unresolved, errorCount = errors.Length, errors = errors.Take(8).Select(d => d.ToString()).ToArray() }),
    new UTF8Encoding(false));
