using System;

namespace XiangqiAssistant.Tests
{
    public static class Program
    {
        public static int Main(string[] args)
        {
            Console.WriteLine("象棋助手 - Windows 版单元测试");
            Console.WriteLine();
            int rc = RuleTests.RunAll();
            Console.WriteLine();
            Console.WriteLine(rc == 0 ? "全部测试通过" : "存在失败");
            return rc;
        }
    }
}
