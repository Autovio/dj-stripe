"""
dj-stripe Transfer model tests
"""
from copy import deepcopy
from unittest.mock import patch

import pytest
from django.test.testcases import TestCase

import stripe_sub5
from djstripe.models import Account, Transfer

from . import (
    FAKE_BALANCE_TRANSACTION_II,
    FAKE_CUSTOM_ACCOUNT,
    FAKE_PLATFORM_ACCOUNT,
    FAKE_STANDARD_ACCOUNT,
    FAKE_TRANSFER,
    AccountDict,
    AssertStripeFksMixin,
)

pytestmark = pytest.mark.django_db


def FAKE_TRANSFER_COMPLETE_REVERSAL():
    data = deepcopy(FAKE_TRANSFER)
    data["reversed"] = True
    data["amount_reversed"] = data["amount"]
    return data


def FAKE_TRANSFER_PARTIAL_REVERSAL():
    data = deepcopy(FAKE_TRANSFER)
    assert data["amount"] > 1
    data["amount_reversed"] = data["amount"] - 1
    return data


class TestTransferStr:
    @pytest.mark.parametrize(
        "fake_transfer_data",
        [
            deepcopy(FAKE_TRANSFER),
            FAKE_TRANSFER_COMPLETE_REVERSAL(),
            FAKE_TRANSFER_PARTIAL_REVERSAL(),
        ],
    )
    @patch.object(Transfer, "_attach_objects_post_save_hook")
    @patch(
        "stripe.Account.retrieve",
        return_value=deepcopy(FAKE_STANDARD_ACCOUNT),
        autospec=True,
    )
    @patch(
        "stripe.BalanceTransaction.retrieve",
        return_value=deepcopy(FAKE_BALANCE_TRANSACTION_II),
        autospec=True,
    )
    @patch("stripe.Transfer.retrieve", autospec=True)
    def test___str__(
        self,
        transfer_retrieve_mock,
        balance_transaction_retrieve_mock,
        account_retrieve_mock,
        transfer__attach_object_post_save_hook_mock,
        fake_transfer_data,
    ):
        transfer_retrieve_mock.return_value = fake_transfer_data
        transfer = Transfer.sync_from_stripe_data(fake_transfer_data)

        if fake_transfer_data["reversed"]:
            assert "$1.00 USD Reversed" == str(transfer)

        elif fake_transfer_data["amount_reversed"]:
            assert "$1.00 USD Partially Reversed" == str(transfer)

        else:
            assert "$1.00 USD" == str(transfer)


class TestTransfer(AssertStripeFksMixin, TestCase):
    @patch.object(Transfer, "_attach_objects_post_save_hook")
    @patch(
        "stripe.Account.retrieve",
        return_value=deepcopy(FAKE_STANDARD_ACCOUNT),
        autospec=True,
    )
    @patch(
        "stripe.BalanceTransaction.retrieve",
        return_value=deepcopy(FAKE_BALANCE_TRANSACTION_II),
        autospec=True,
    )
    @patch(
        "stripe.Transfer.retrieve", return_value=deepcopy(FAKE_TRANSFER), autospec=True
    )
    def test_sync_from_stripe_data(
        self,
        transfer_retrieve_mock,
        balance_transaction_retrieve_mock,
        account_retrieve_mock,
        transfer__attach_object_post_save_hook_mock,
    ):
        transfer = Transfer.sync_from_stripe_data(deepcopy(FAKE_TRANSFER))

        balance_transaction_retrieve_mock.assert_not_called()
        transfer_retrieve_mock.assert_not_called()

        assert (
            transfer.balance_transaction.id
            == FAKE_TRANSFER["balance_transaction"]["id"]
        )
        # assert transfer.destination.id == FAKE_TRANSFER["destination"]
        assert transfer.destination == FAKE_TRANSFER["destination"]

        self.assert_fks(
            transfer,
            expected_blank_fks={"djstripe.BalanceTransaction.included_in_payout"},
        )

    @patch.object(Transfer, "_attach_objects_post_save_hook")
    @patch(
        "stripe.Account.retrieve",
        return_value=deepcopy(FAKE_STANDARD_ACCOUNT),
        autospec=True,
    )
    @patch(
        "stripe.BalanceTransaction.retrieve",
        return_value=deepcopy(FAKE_BALANCE_TRANSACTION_II),
        autospec=True,
    )
    @patch(
        "stripe.Transfer.retrieve", return_value=deepcopy(FAKE_TRANSFER), autospec=True
    )
    def test_fee(
        self,
        transfer_retrieve_mock,
        balance_transaction_retrieve_mock,
        account_retrieve_mock,
        transfer__attach_object_post_save_hook_mock,
    ):
        transfer = Transfer.sync_from_stripe_data(deepcopy(FAKE_TRANSFER))
        assert transfer.fee == FAKE_BALANCE_TRANSACTION_II["fee"]
        assert transfer.fee == transfer.balance_transaction.fee

    @patch.object(Transfer, "_attach_objects_post_save_hook")
    @patch(
        "stripe.Account.retrieve",
        return_value=deepcopy(FAKE_STANDARD_ACCOUNT),
        autospec=True,
    )
    @patch(
        "stripe.BalanceTransaction.retrieve",
        return_value=deepcopy(FAKE_BALANCE_TRANSACTION_II),
        autospec=True,
    )
    @patch(
        "stripe.Transfer.retrieve", return_value=deepcopy(FAKE_TRANSFER), autospec=True
    )
    def test_get_stripe_dashboard_url(
        self,
        transfer_retrieve_mock,
        balance_transaction_retrieve_mock,
        account_retrieve_mock,
        transfer__attach_object_post_save_hook_mock,
    ):
        transfer = Transfer.sync_from_stripe_data(deepcopy(FAKE_TRANSFER))

        assert transfer.get_stripe_dashboard_url() == (
            f"{transfer._get_base_stripe_dashboard_url()}"
            f"connect/{transfer.stripe_dashboard_item_name}/{transfer.id}"
        )


class TestTransferOwnerAccount:
    """
    A transfer is never owned by its destination, even when it is fetched
    through it (e.g. as the source_transfer of the payment it created there).
    """

    @pytest.fixture
    def platform_account(self):
        return Account.objects.get(id=FAKE_PLATFORM_ACCOUNT["id"])

    @pytest.fixture
    def destination_account(self):
        return FAKE_CUSTOM_ACCOUNT.create()

    @pytest.fixture
    def paying_account(self):
        data = AccountDict(deepcopy(FAKE_CUSTOM_ACCOUNT))
        data["id"] = "acct_1PayingConnectedAcc"
        return data.create()

    @staticmethod
    def transfer_data(destination, fetched_with, transfer_id=FAKE_TRANSFER["id"]):
        data = deepcopy(FAKE_TRANSFER)
        data.update(id=transfer_id, destination=destination, balance_transaction=None)
        return stripe_sub5.Transfer.construct_from(
            data, key="sk_test_fake", stripe_account=fetched_with
        )

    def test_fetched_through_destination_is_owned_by_platform(
        self, platform_account, destination_account
    ):
        data = self.transfer_data(destination_account.id, destination_account.id)

        assert Transfer._find_owner_account(data) == platform_account

    def test_stored_with_destination_as_owner_is_repaired(
        self, platform_account, destination_account
    ):
        Transfer.objects.create(
            id=FAKE_TRANSFER["id"],
            amount=1,
            currency="usd",
            destination=destination_account.id,
            djstripe_owner_account=destination_account,
        )
        data = self.transfer_data(destination_account.id, destination_account.id)

        assert Transfer._find_owner_account(data) == platform_account

    def test_stored_with_another_owner_keeps_it(
        self, destination_account, paying_account
    ):
        Transfer.objects.create(
            id=FAKE_TRANSFER["id"],
            amount=1,
            currency="usd",
            destination=destination_account.id,
            djstripe_owner_account=paying_account,
        )
        data = self.transfer_data(destination_account.id, destination_account.id)

        assert Transfer._find_owner_account(data) == paying_account

    def test_fetched_through_another_account_is_owned_by_it(
        self, destination_account, paying_account
    ):
        data = self.transfer_data(destination_account.id, paying_account.id)

        assert Transfer._find_owner_account(data) == paying_account

    def test_fetched_without_account_is_owned_by_platform(
        self, platform_account, destination_account
    ):
        data = self.transfer_data(destination_account.id, None)

        assert Transfer._find_owner_account(data) == platform_account

    @patch.object(Transfer, "_attach_objects_post_save_hook")
    def test_sync_through_destination_stores_platform_as_owner(
        self, attach_objects_post_save_hook_mock, platform_account, destination_account
    ):
        data = self.transfer_data(destination_account.id, destination_account.id)

        transfer = Transfer.sync_from_stripe_data(data)

        assert transfer.djstripe_owner_account == platform_account
