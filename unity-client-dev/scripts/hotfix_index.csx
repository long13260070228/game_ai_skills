// Read ECMA-335 metadata and method bodies. No Assembly.Load, Resolve, game entry or symbol server.
using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Text;
using System.Web.Script.Serialization;
using Mono.Cecil;
using Mono.Cecil.Cil;

/// <summary>Construct candidate generator spellings separately from the precise Cecil identity.</summary>
string TypeName(TypeReference type, MethodReference method)
{
    if (type is GenericParameter parameter)
    {
        var args = parameter.Type == GenericParameterType.Method
            ? (method as GenericInstanceMethod)?.GenericArguments
            : (method?.DeclaringType as GenericInstanceType)?.GenericArguments;
        if (args != null && parameter.Position < args.Count)
            return TypeName(args[parameter.Position], null);
        return parameter.FullName;
    }
    if (type is GenericInstanceType generic)
        return System.Text.RegularExpressions.Regex.Replace(generic.ElementType.FullName, @"\x60\d+", "")
            .Replace('/', '.') + "<" + String.Join(",", generic.GenericArguments.Select(t => TypeName(t, method))) + ">";
    if (type is ArrayType array) return TypeName(array.ElementType, method) + "[" + new String(',', array.Rank - 1) + "]";
    if (type is ByReferenceType reference) return TypeName(reference.ElementType, method) + "&";
    return type.FullName.Replace('/', '.');
}

string Lookup(MethodReference method)
{
    var generic = method as GenericInstanceMethod;
    var suffix = generic == null ? "" : "<" + String.Join(",", generic.GenericArguments.Select(t => TypeName(t, method))) + ">";
    var key = TypeName(method.DeclaringType, method) + "::" + method.Name + suffix + "(" +
        String.Join(",", method.Parameters.Select(p => TypeName(p.ParameterType, method))) + ")";
    if (method.Name == "op_Implicit" || method.Name == "op_Explicit")
        key += "->" + TypeName(method.ReturnType, method);
    return key;
}

/// <summary>Include assembly scopes of type arguments, not only the short declaring type name.</summary>
string Qualified(TypeReference type)
{
    if (type is GenericParameter parameter)
        return (parameter.Type == GenericParameterType.Method ? "!!" : "!") + parameter.Position;
    if (type is GenericInstanceType generic)
        return Qualified(generic.ElementType) + "<" + String.Join(",", generic.GenericArguments.Select(Qualified)) + ">";
    if (type is TypeSpecification spec)
        return spec.FullName + "@" + Qualified(spec.ElementType);
    return "[" + (type.Scope is AssemblyNameReference external ? external.FullName : type.Scope?.Name) + "]" + type.FullName;
}

string Signature(MethodReference method)
{
    var generic = method as GenericInstanceMethod;
    var args = generic == null ? "" : "<" + String.Join(",", generic.GenericArguments.Select(Qualified)) + ">";
    return (method.HasThis ? "instance " : "static ") + Qualified(method.ReturnType) + " " +
        Qualified(method.DeclaringType) + "::" + method.Name + args + "(" +
        String.Join(",", method.Parameters.Select(p => Qualified(p.ParameterType))) + ")";
}

var rows = new Dictionary<string, Dictionary<string, object>>();

/// <summary>Group repeated IL uses of one exact dependency and keep every caller and offset.</summary>
void Record(string kind, string identity, string display, string caller, string lookup = "")
{
    var id = kind + "|" + identity;
    if (!rows.TryGetValue(id, out var item))
    {
        item = new Dictionary<string, object> { ["kind"] = kind, ["display"] = display,
            ["lookup"] = lookup, ["sites"] = new List<string>() };
        rows[id] = item;
    }
    ((List<string>)item["sites"]).Add(caller);
}

var json = new JavaScriptSerializer { MaxJsonLength = Int32.MaxValue };
using (var mod = ModuleDefinition.ReadModule(Args[0], new ReaderParameters { ReadSymbols = false, InMemory = true }))
{
    if (mod.Assembly == null) throw new InvalidDataException("Expected a managed assembly");
    foreach (var type in mod.GetTypes())
    {
        var bases = type.Interfaces.Select(i => i.InterfaceType).ToList();
        if (type.BaseType != null) bases.Add(type.BaseType);
        foreach (var parent in bases)
        {
            if (parent.Scope is AssemblyNameReference && parent.FullName != "System.Object" &&
                parent.FullName != "System.ValueType" && parent.FullName != "System.Enum")
                Record("adapter", Qualified(parent), TypeName(parent, null), type.FullName);
        }
        foreach (var method in type.Methods.Where(m => m.HasBody))
        {
            foreach (var instruction in method.Body.Instructions)
            {
                var caller = method.FullName + " IL_" + instruction.Offset.ToString("x4");
                if (instruction.Operand is MethodReference reference)
                {
                    var declaring = reference.DeclaringType;
                    if (!(declaring.Scope is AssemblyNameReference)) continue;
                    var key = Lookup(reference);
                    var kind = "member";
                    var previous = instruction.Previous?.OpCode.Code;
                    if ((reference.Name == ".ctor" && (previous == Code.Ldftn || previous == Code.Ldvirtftn)) ||
                        declaring.FullName.StartsWith("System.Action") || declaring.FullName.StartsWith("System.Func") ||
                        declaring.FullName.StartsWith("UnityEngine.Events.UnityAction"))
                        kind = "delegate";
                    else if (declaring.Namespace == "System.Reflection" || declaring.FullName == "System.Activator" ||
                             declaring.FullName == "System.Type" || reference.Name == "MakeGenericMethod")
                        kind = "dynamic";
                    Record(kind, Signature(reference), key, caller, key);
                }
                else if (instruction.Operand is FieldReference field && field.DeclaringType.Scope is AssemblyNameReference)
                {
                    var op = instruction.OpCode.Name;
                    Record("field", op + " " + Qualified(field.DeclaringType) + "::" + field.Name +
                           ":" + Qualified(field.FieldType), op + " " + field.FullName, caller);
                }
                else if (instruction.Operand is TypeReference used && used.Scope is AssemblyNameReference)
                    Record("type", Qualified(used), TypeName(used, null), caller);
                else if (instruction.OpCode.Code == Code.Calli)
                    Record("dynamic", "calli " + instruction.Operand, "calli", caller);
            }
        }
    }
    // TypeRef also covers external types used only in declarations, constraints or attributes.
    var metadataTypes = mod.GetTypeReferences().Where(t => t.Scope is AssemblyNameReference)
        .Select(Qualified).Distinct().OrderBy(n => n).ToArray();
    var output = new { assembly = mod.Assembly.Name.FullName, mvid = mod.Mvid.ToString(), metadataTypes,
        references = mod.AssemblyReferences.Select(a => a.FullName).OrderBy(n => n).ToArray(), rows };
    File.WriteAllText(Args[1], json.Serialize(output), new UTF8Encoding(false));
}
