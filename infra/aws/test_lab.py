"""AWS에 접속하지 않고 오계정·스택 충돌·중복 실행·응답 지연 방어를 확인한다."""
import unittest
from unittest.mock import MagicMock, patch

from botocore.exceptions import ClientError
import lab


class GuardTests(unittest.TestCase):
    @patch("lab.boto3.Session")
    def test_wrong_account_or_root(self, session):
        # 프로필 이름만 맞고 계정이 다른 경우에도 배포를 중단해야 한다.
        sts = session.return_value.client.return_value
        for account, arn in [("000000009999", "arn:aws:iam::000000009999:user/demo"),
                             ("000000001234", "arn:aws:iam::000000001234:root")]:
            sts.get_caller_identity.return_value = {"Account": account, "Arn": arn}
            with self.assertRaises(ValueError):
                lab.personal_session("1234")
        session.assert_called_with(profile_name="ryucho7-lab", region_name="ap-southeast-2")

    def test_existing_stack(self):
        cfn = MagicMock()
        cfn.describe_stacks.return_value = {"Stacks": [{"Tags": []}]}
        with self.assertRaises(ValueError):
            lab.current(cfn)
        cfn.describe_stacks.side_effect = ClientError({"Error": {
            "Code": "AccessDenied", "Message": "Access denied"}}, "DescribeStacks")
        with self.assertRaises(ClientError):
            lab.current(cfn)

    @patch("lab.time.sleep")
    def test_poll_does_not_resend(self, sleep):
        # 결과가 늦게 도착해도 새 명령을 보내지 않는다.
        ssm = MagicMock()
        ssm.describe_instance_information.return_value = {"InstanceInformationList": [{"PingStatus": "Online"}]}
        ssm.get_command_invocation.side_effect = [{"Status": "InProgress"},
            {"Status": "Success", "StandardOutputContent": "ORDERS_OK SETTLEMENT_OK"}]
        with patch("builtins.print"):
            lab.verify(ssm, "test-instance")
        ssm.send_command.assert_called_once()
        self.assertEqual(ssm.get_command_invocation.call_count, 2)

    def test_incomplete_or_tampered(self):
        with self.assertRaises(ValueError):
            lab.outputs({"StackStatus": "CREATE_IN_PROGRESS"})
        with self.assertRaises(ValueError):
            lab.upload(MagicMock(), {"Digest": "0"*64}, lab.TEMPLATE)

    def test_same_name_with_different_stack_id(self):
        # 실패한 스택을 정리한 뒤 같은 이름으로 새 서버를 만들더라도 이전 요청이 업로드하면 안 된다.
        cfn = MagicMock()
        cfn.create_stack.return_value = {"StackId": "first-stack"}
        cfn.describe_stacks.return_value = {"Stacks": [{"Tags": [lab.MARK], "StackId": "second-stack"}]}
        with patch("builtins.print"), self.assertRaises(ValueError):
            lab.create(cfn, lab.TEMPLATE)
        self.assertEqual(cfn.get_waiter.return_value.wait.call_args.kwargs["StackName"], "first-stack")

    def test_upload_never_overwrites(self):
        # 객체가 이미 보인다면 업로드를 시작하지 않는다. 완료 시점에도 중복 생성을 차단한다.
        session = MagicMock()
        s3 = session.client.return_value
        values = {"Digest": lab.sha(lab.TEMPLATE), "Bucket": "demo"}
        with self.assertRaises(ValueError):
            lab.upload(session, values, lab.TEMPLATE)
        s3.create_multipart_upload.assert_not_called()
        s3.head_object.side_effect = ClientError({"Error": {"Code": "404"}}, "HeadObject")
        s3.create_multipart_upload.return_value = {"UploadId": "demo"}
        s3.upload_part.return_value = {"ETag": "a"}
        with patch("builtins.print"):
            lab.upload(session, values, lab.TEMPLATE)
        self.assertEqual(s3.complete_multipart_upload.call_args.kwargs["IfNoneMatch"], "*")

    @patch("lab.personal_session")
    @patch("lab.client")
    def test_create_never_replaces_existing(self, client, session):
        cfn = client.return_value
        cfn.describe_stacks.return_value = {"Stacks": [{"Tags": [lab.MARK]}]}
        with patch("sys.argv", ["lab.py", "create", "--suffix", "1234", "--confirm", lab.STACK,
                                "--bundle", str(lab.TEMPLATE)]), self.assertRaises(ValueError):
            lab.main()
        cfn.create_stack.assert_not_called()
        cfn.delete_stack.assert_not_called()


if __name__ == "__main__":
    unittest.main()
