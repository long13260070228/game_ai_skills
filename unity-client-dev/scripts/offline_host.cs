using System;
using System.IO;

/// <summary>临时进程只加载固定测试程序集，不接收外部业务 DLL 或用例参数。</summary>
internal static class OfflineHost
{
    // 未完成或执行异常的用例不报告为通过。
    public static int Main()
    {
        try { Run(); return 0; }
        catch (Exception error)
        {
            // Editor 依赖可能不支持独立进程里的异常格式化。
            for (var cause = error; cause != null; cause = cause.InnerException)
                Console.Error.WriteLine(cause.GetType().FullName + " " + cause.Message);
            return 1;
        }
    }

    private static void Run()
    {
        var domain = new ILRuntime.Runtime.Enviorment.AppDomain();
        try { Execute(domain); }
        finally { domain.Dispose(); }
    }

    private static void Execute(ILRuntime.Runtime.Enviorment.AppDomain domain)
    {
        using (var stream = File.OpenRead("Cases.dll"))
        {
            domain.LoadAssembly(stream);
            foreach (var method in new[] { "Sign", "Reward", "Action" })
            {
                Console.WriteLine("Testing " + method);
                var result = domain.Invoke("Cases", method, null, new object[0]);
                Console.WriteLine(method + "=" + Convert.ToBoolean(result));
            }
        }
    }
}
